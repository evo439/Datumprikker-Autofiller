import datetime
import time
from urllib.parse import urlparse
import pytz
import update_dependencies
update_dependencies.update_dependencies()

from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC

import config
from config import NAAM, EMAIL
from calendar_integration import get_calendar_events, check_conflict, LOCAL_TZ
from browser_utils import get_driver


LETTUCEMEET_GRAPHQL_URL = "https://api.lettucemeet.com/graphql"
BLOCKS_PER_HOUR = 2  # LettuceMeet gebruikt blokken van 30 minuten


def extract_event_id(url):
    """
    Haalt de LettuceMeet event-ID uit een URL zoals https://lettucemeet.com/l/XXXXX.
    """
    parsed = urlparse(url.strip())
    parts = [p for p in parsed.path.split("/") if p]
    if not parts:
        return ""
    # Standaard pad is /l/<event_id>
    if len(parts) >= 2 and parts[0].lower() == "l":
        return parts[1]
    return parts[-1]


def _resolve_event_timezone(tz_name):
    """
    Geeft een pytz timezone terug op basis van event.timeZone, met fallback naar LOCAL_TZ.
    """
    if tz_name:
        try:
            return pytz.timezone(tz_name)
        except Exception:
            pass
    return LOCAL_TZ


def _parse_poll_hour(time_str, default_hour):
    """
    Parseert een LettuceMeet Time scalar (bijv. '09:00:00Z') naar het uur (int).
    """
    if not time_str or len(time_str) < 2:
        return default_hour
    try:
        return int(time_str[:2])
    except ValueError:
        return default_hour


def compute_lettucemeet_availabilities(event_info, events):
    """
    Berekent beschikbare 30-minuten tijdsloten voor een LettuceMeet event en voegt
    aaneengesloten vrije blokken per dag samen tot {start, end} ranges in het
    formaat dat LettuceMeet verwacht (wandkloktijd in event.timeZone met 'Z'-suffix).

    Geeft terug: (availabilities, available_slot_count, busy_slot_count)
    """
    event_tz = _resolve_event_timezone(event_info.get("timeZone"))
    poll_dates = sorted(d for d in (event_info.get("pollDates") or []) if d)
    start_hour = _parse_poll_hour(event_info.get("pollStartTime"), 9)
    end_hour = _parse_poll_hour(event_info.get("pollEndTime"), 17)

    hours_in_poll = (end_hour - start_hour) % 24
    if hours_in_poll == 0:
        hours_in_poll = 24

    slot_minutes = 60 // BLOCKS_PER_HOUR
    total_slots_per_day = hours_in_poll * BLOCKS_PER_HOUR
    delta = datetime.timedelta(minutes=slot_minutes)

    availabilities = []
    available_count = 0
    busy_count = 0

    for date_str in poll_dates:
        try:
            base_date = datetime.date.fromisoformat(date_str[:10])
        except ValueError:
            print(f"Ongeldige datum overgeslagen: {date_str}")
            continue

        day_start_naive = datetime.datetime(
            base_date.year, base_date.month, base_date.day, start_hour, 0, 0
        )
        curr_dt = event_tz.localize(day_start_naive)

        range_start_str = None
        range_end_str = None

        for _ in range(total_slots_per_day):
            slot_end = event_tz.normalize(curr_dt + delta)
            is_busy = check_conflict(curr_dt, slot_end, events)

            if is_busy:
                busy_count += 1
                if range_start_str is not None:
                    availabilities.append({
                        "start": range_start_str,
                        "end": range_end_str,
                    })
                    range_start_str = None
                    range_end_str = None
            else:
                available_count += 1
                # LettuceMeet verwacht wandkloktijd in event.timeZone met 'Z' suffix (setToUtc)
                slot_start_fmt = curr_dt.strftime("%Y-%m-%dT%H:%M:%SZ")
                slot_end_fmt = slot_end.strftime("%Y-%m-%dT%H:%M:%SZ")
                if range_start_str is None:
                    range_start_str = slot_start_fmt
                range_end_str = slot_end_fmt

            curr_dt = slot_end

        if range_start_str is not None:
            availabilities.append({
                "start": range_start_str,
                "end": range_end_str,
            })

    return availabilities, available_count, busy_count


def _extract_lettucemeet_event_info(driver, event_id):
    """
    Haalt de event-gegevens op via de LettuceMeet GraphQL API vanuit de browsercontext.
    """
    js_code = """
    var callback = arguments[arguments.length - 1];
    var graphqlUrl = arguments[0];
    var eventId = arguments[1];

    async function loadEvent() {
        try {
            var query = `
                query EventQuery($id: ID!) {
                    event(id: $id) {
                        id
                        title
                        description
                        type
                        timeZone
                        pollStartTime
                        pollEndTime
                        pollDates
                        maxScheduledDurationMins
                        isScheduled
                        pollResponses {
                            id
                            user {
                                __typename
                                ... on AnonymousUser {
                                    name
                                    email
                                }
                                ... on User {
                                    id
                                    name
                                    email
                                }
                            }
                        }
                    }
                }
            `;

            var headers = { 'Content-Type': 'application/json' };
            var token = localStorage.getItem('akoko:session_token');
            if (token) {
                headers['Authorization'] = 'Bearer ' + token;
            }

            var resp = await fetch(graphqlUrl, {
                method: 'POST',
                headers: headers,
                body: JSON.stringify({
                    query: query,
                    variables: { id: eventId }
                })
            });

            if (!resp.ok) {
                var txt = await resp.text();
                callback({ error: 'HTTP ' + resp.status + ': ' + txt });
                return;
            }

            var json = await resp.json();
            if (json.errors && json.errors.length > 0) {
                callback({ error: json.errors.map(function(e) { return e.message; }).join('; ') });
                return;
            }

            var ev = json.data && json.data.event;
            if (!ev) {
                callback({ error: 'Kon LettuceMeet event niet vinden (ongeldige link of event verwijderd).' });
                return;
            }

            callback({ success: true, event: ev });
        } catch (err) {
            callback({ error: err.toString() });
        }
    }

    loadEvent();
    """
    return driver.execute_async_script(js_code, LETTUCEMEET_GRAPHQL_URL, event_id)


def _find_existing_anonymous_response_id(poll_responses, name, email):
    """
    Zoekt of er al een anonieme reactie bestaat met dezelfde naam (en optioneel e-mailadres),
    zodat we die kunnen bijwerken in plaats van een duplicaat aan te maken.
    """
    target_name = (name or "").strip().lower()
    target_email = (email or "").strip().lower()

    for resp in poll_responses or []:
        user = resp.get("user") or {}
        if user.get("__typename") != "AnonymousUser":
            continue
        u_name = (user.get("name") or "").strip().lower()
        u_email = (user.get("email") or "").strip().lower()
        if u_name == target_name and (not target_email or not u_email or u_email == target_email):
            return resp.get("id")
    return None


def _submit_lettucemeet_availability(driver, event_id, name, email, availabilities, existing_response_id=None):
    """
    Slaat de beschikbaarheid op via de LettuceMeet GraphQL API (updatePollResponse of createPollResponse).
    """
    js_code = """
    var callback = arguments[arguments.length - 1];
    var graphqlUrl = arguments[0];
    var eventId = arguments[1];
    var name = arguments[2];
    var email = arguments[3];
    var availabilities = arguments[4];
    var existingResponseId = arguments[5];

    async function runGraphql(query, variables) {
        var headers = { 'Content-Type': 'application/json' };
        var token = localStorage.getItem('akoko:session_token');
        if (token) {
            headers['Authorization'] = 'Bearer ' + token;
        }
        var resp = await fetch(graphqlUrl, {
            method: 'POST',
            headers: headers,
            body: JSON.stringify({ query: query, variables: variables })
        });
        var text = await resp.text();
        var parsed = null;
        try { parsed = JSON.parse(text); } catch (e) {}
        return { ok: resp.ok, status: resp.status, json: parsed, text: text };
    }

    async function submit() {
        try {
            if (existingResponseId) {
                var updateMutation = `
                    mutation UpdatePollResponseMutation($input: UpdatePollResponseInput!) {
                        updatePollResponse(input: $input) {
                            pollResponse {
                                id
                                availabilities {
                                    start
                                    end
                                }
                            }
                        }
                    }
                `;
                var upd = await runGraphql(updateMutation, {
                    input: {
                        id: existingResponseId,
                        availabilities: availabilities
                    }
                });
                if (upd.ok && upd.json && (!upd.json.errors || upd.json.errors.length === 0)) {
                    callback({ ok: true, mode: 'updated' });
                    return;
                }
            }

            var createMutation = `
                mutation CreatePollResponseMutation($input: CreatePollResponseInput!) {
                    createPollResponse(input: $input) {
                        pollResponse {
                            id
                            availabilities {
                                start
                                end
                            }
                        }
                    }
                }
            `;
            var res = await runGraphql(createMutation, {
                input: {
                    eventId: eventId,
                    name: name,
                    email: email || "",
                    availabilities: availabilities
                }
            });

            if (!res.ok) {
                callback({ ok: false, error: 'HTTP ' + res.status + ': ' + res.text });
                return;
            }
            if (res.json && res.json.errors && res.json.errors.length > 0) {
                callback({
                    ok: false,
                    error: res.json.errors.map(function(e) { return e.message; }).join('; ')
                });
                return;
            }

            callback({ ok: true, mode: 'created' });
        } catch (err) {
            callback({ ok: false, error: err.toString() });
        }
    }

    submit();
    """
    return driver.execute_async_script(
        js_code,
        LETTUCEMEET_GRAPHQL_URL,
        event_id,
        name,
        email,
        availabilities,
        existing_response_id,
    )


def run_lettucemeet(url=None):
    target_url = (url or "").strip()
    if not target_url:
        target_url = input("Voer de LettuceMeet URL in (bijv. https://lettucemeet.com/l/...): ").strip()
        if not target_url:
            print("Geen URL opgegeven. Bewerking geannuleerd.")
            return

    event_id = extract_event_id(target_url)
    if not event_id:
        print("Kon geen geldig LettuceMeet event-ID uit de URL halen.")
        return

    name = NAAM
    if not name or "YOUR_NAME_HERE" in name:
        name = input("Voer je naam in: ").strip() or "Deelnemer"

    email = EMAIL
    if not email or "YOUR_EMAIL_HERE" in email:
        email = input("Voer je e-mailadres in (optioneel, druk op Enter om over te slaan): ").strip()

    print("\nAgenda-afspraken ophalen uit Google Calendar...")
    events = get_calendar_events()

    browser_pref = getattr(config, "BROWSER", "auto")
    driver = get_driver(browser_pref)
    wait = WebDriverWait(driver, 20)

    try:
        print(f"Navigeren naar {target_url}...")
        driver.get(target_url)

        # 1. Wachten tot de React-app geladen is
        wait.until(EC.presence_of_element_located((By.CSS_SELECTOR, "#root, body")))
        time.sleep(2)

        # 2. Event info ophalen via GraphQL
        print("LettuceMeet event details ophalen...")
        info = _extract_lettucemeet_event_info(driver, event_id)

        if not info or not info.get("success"):
            err = info.get("error", "Onbekende fout") if info else "Geen respons van pagina"
            print(f"Wachten op laden van pagina: {err}...")
            time.sleep(3)
            info = _extract_lettucemeet_event_info(driver, event_id)

        if not info or not info.get("success"):
            raise RuntimeError(f"Kon event-opties niet laden: {info.get('error') if info else 'Onbekend'}")

        event_data = info["event"]
        poll_title = event_data.get("title", "LettuceMeet Poll")
        poll_dates = event_data.get("pollDates") or []
        poll_tz = event_data.get("timeZone") or str(LOCAL_TZ)
        start_time = (event_data.get("pollStartTime") or "09:00:00Z")[:5]
        end_time = (event_data.get("pollEndTime") or "17:00:00Z")[:5]

        print(f"\nPoll gevonden: '{poll_title}'")
        print(f"Tijdzone van poll: {poll_tz}")
        print(f"Tijdvenster per dag: {start_time} - {end_time}")
        print(f"Aantal voorgestelde datums: {len(poll_dates)}")

        if event_data.get("isScheduled"):
            print("Let op: Deze LettuceMeet poll is al definitief ingepland (scheduled).")

        # 3. Beschikbaarheid berekenen (blokken van 30 minuten)
        print("\nTijdsloten controleren (stappen van 30 min)...")
        availabilities, available_count, busy_count = compute_lettucemeet_availabilities(
            event_data, events
        )

        print(
            f"\nResultaat: {available_count} beschikbare blokken "
            f"({len(availabilities)} aaneengesloten tijdvakken), {busy_count} bezette blokken."
        )

        # 4. Opslaan in LettuceMeet
        existing_id = _find_existing_anonymous_response_id(
            event_data.get("pollResponses"), name, email
        )
        if existing_id:
            print(f"Bestaande reactie gevonden voor {name}; beschikbaarheid bijwerken...")
        else:
            print(f"Beschikbaarheid insturen voor {name}" + (f" ({email})" if email else "") + "...")

        save_result = _submit_lettucemeet_availability(
            driver,
            event_id=event_data.get("id") or event_id,
            name=name,
            email=email,
            availabilities=availabilities,
            existing_response_id=existing_id,
        )

        if save_result and save_result.get("ok"):
            action_str = "bijgewerkt" if save_result.get("mode") == "updated" else "opgeslagen"
            print(f"Beschikbaarheid succesvol {action_str} in LettuceMeet!")
            time.sleep(1)
            driver.refresh()
            print("Pagina vernieuwd: controleer je ingevulde beschikbaarheid.")
        else:
            err_msg = save_result.get("error", "Onbekende fout") if save_result else "Geen respons"
            print(f"Let op bij opslaan: {err_msg}")

        print("\nAgent is klaar met invullen van LettuceMeet. Controleer de pagina.")

    finally:
        input("\nKlaar? Druk op Enter om de browser te sluiten...")
        try:
            driver.quit()
        except Exception:
            pass


if __name__ == "__main__":
    run_lettucemeet()
