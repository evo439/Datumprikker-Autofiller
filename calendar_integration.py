import datetime
import os.path
import re
import pytz

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

SCOPES = ['https://www.googleapis.com/auth/calendar.readonly']
LOCAL_TZ = pytz.timezone("Europe/Amsterdam")
DEFAULT_EXCLUDED_CALENDARS = {
    'verjaardagen',
    'birthdays',
    'feestdagen in nederland',
    'holidays in netherlands',
    'tasks',
}


def parse_calendar_selection(input_str, total_count, default_indices):
    """
    Parseert gebruikersinvoer voor multi-select van agenda's (1-indexed).
    Ondersteunt bijv. '1, 2, 3', '1 3', '1-3, 5', 'alle'/'all', of leeg (standaardselectie).
    Geeft een gesorteerde lijst met 0-based indices terug, of None bij ongeldige invoer.
    """
    cleaned = (input_str or "").strip().lower()
    if not cleaned:
        return sorted(default_indices)

    if cleaned in ("alle", "all", "*"):
        return list(range(total_count))

    selected = set()
    # Splits op komma's en/of spaties
    tokens = [t for t in re.split(r'[\s,]+', cleaned) if t]
    if not tokens:
        return None

    for token in tokens:
        range_match = re.fullmatch(r'(\d+)-(\d+)', token)
        if range_match:
            start = int(range_match.group(1))
            end = int(range_match.group(2))
            if start < 1 or end < 1 or start > total_count or end > total_count or start > end:
                return None
            for idx in range(start - 1, end):
                selected.add(idx)
        elif token.isdigit():
            num = int(token)
            if num < 1 or num > total_count:
                return None
            selected.add(num - 1)
        else:
            return None

    return sorted(selected) if selected else None


def select_calendars_interactively(calendars):
    """
    Toont alle beschikbare Google Calendar agenda's in de terminal en laat de gebruiker
    één of meerdere agenda's kiezen om op conflicten te controleren.
    """
    if not calendars:
        return []

    default_indices = [
        i for i, cal in enumerate(calendars)
        if cal.get('summary', '').strip().lower() not in DEFAULT_EXCLUDED_CALENDARS
    ]
    if not default_indices:
        default_indices = [0]

    default_display = ", ".join(str(i + 1) for i in default_indices)

    print("\n" + "=" * 55)
    print("       KIES AGENDA'S OM TE CONTROLEREN")
    print("=" * 55)
    for idx, cal in enumerate(calendars, start=1):
        name = cal.get('summary', '(Naamloos)')
        primary_tag = " (primair)" if cal.get('primary') else ""
        marker = "x" if (idx - 1) in default_indices else " "
        print(f"  {idx}) [{marker}] {name}{primary_tag}")
    print("-" * 55)
    print("Voer nummers in (bijv. '1, 2, 3' of '1-3'), 'alle' voor alles,")
    print(f"of druk op Enter voor de standaardselectie [{default_display}].")

    while True:
        try:
            choice = input("Welke agenda('s) wil je meenemen? ").strip()
        except (KeyboardInterrupt, EOFError):
            print("\nStandaardselectie gebruikt.")
            chosen_indices = default_indices
            break

        parsed = parse_calendar_selection(choice, len(calendars), default_indices)
        if parsed is not None:
            chosen_indices = parsed
            break
        print(f"Ongeldige invoer. Kies nummers tussen 1 en {len(calendars)} (bijv. '1, 3' of '1-3') of 'alle'.")

    chosen_calendars = [calendars[i] for i in chosen_indices]
    chosen_names = ", ".join(c.get('summary', '(Naamloos)') for c in chosen_calendars)
    print(f"Geselecteerde agenda('s): {chosen_names}")
    return chosen_calendars


def _get_calendar_service():
    creds = None
    if os.path.exists('token.json'):
        creds = Credentials.from_authorized_user_file('token.json', SCOPES)
    if not creds or not creds.valid:
        try:
            if creds and creds.expired and creds.refresh_token:
                creds.refresh(Request())
            else:
                flow = InstalledAppFlow.from_client_secrets_file('credentials.json', SCOPES)
                creds = flow.run_local_server(port=0)
        except Exception:
            # Refresh token is likely expired or invalid, request a new one
            flow = InstalledAppFlow.from_client_secrets_file('credentials.json', SCOPES)
            creds = flow.run_local_server(port=0)
        with open('token.json', 'w') as token:
            token.write(creds.to_json())

    return build('calendar', 'v3', credentials=creds)


def get_calendar_events(interactive=True, time_min=None, time_max=None):
    service = _get_calendar_service()

    # Gebruik standaard vanaf 14 dagen geleden (zodat eerdere dagen/ochtenden in
    # dezelfde week ook worden meegenomen) tot 1 jaar vooruit.
    now_utc = datetime.datetime.now(datetime.timezone.utc)
    if time_min is None:
        time_min = (now_utc - datetime.timedelta(days=14)).isoformat()
    elif isinstance(time_min, datetime.datetime):
        time_min = time_min.isoformat()

    if time_max is None:
        time_max = (now_utc + datetime.timedelta(days=365)).isoformat()
    elif isinstance(time_max, datetime.datetime):
        time_max = time_max.isoformat()

    # Haal alle kalenders op (inclusief paginering)
    calendars = []
    cal_page_token = None
    while True:
        calendars_result = service.calendarList().list(pageToken=cal_page_token).execute()
        calendars.extend(calendars_result.get('items', []))
        cal_page_token = calendars_result.get('nextPageToken')
        if not cal_page_token:
            break

    if interactive:
        selected_calendars = select_calendars_interactively(calendars)
    else:
        selected_calendars = [
            cal for cal in calendars
            if cal.get('summary', '').strip().lower() not in DEFAULT_EXCLUDED_CALENDARS
        ]

    all_events = []
    for calendar in selected_calendars:
        cal_name = calendar.get('summary', '')
        try:
            page_token = None
            while True:
                events_result = service.events().list(
                    calendarId=calendar['id'],
                    timeMin=time_min,
                    timeMax=time_max,
                    maxResults=2500,
                    singleEvents=True,
                    orderBy='startTime',
                    pageToken=page_token,
                ).execute()
                all_events.extend(events_result.get('items', []))
                page_token = events_result.get('nextPageToken')
                if not page_token:
                    break
        except Exception as e:
            print(f"Kon events voor kalender '{cal_name}' niet ophalen: {e}")

    print(f"{len(all_events)} afspraken opgehaald uit {len(selected_calendars)} agenda('s).")
    return all_events


def check_conflict(prikker_start, prikker_end, events):
    """
    Vergelijkt een tijdslot met je Google Calendar events.
    """
    for event in events:
        if event.get('status') == 'cancelled':
            continue

        start_dict = event.get('start') or {}
        end_dict = event.get('end') or {}

        # Negeer evenementen die de hele dag duren (deze hebben een 'date' veld i.p.v. 'dateTime')
        if 'date' in start_dict or 'dateTime' not in start_dict:
            continue

        ev_start_str = start_dict.get('dateTime')
        ev_end_str = end_dict.get('dateTime')
        if not ev_start_str or not ev_end_str:
            continue

        # Parse ISO naar datetime objecten
        ev_start = datetime.datetime.fromisoformat(ev_start_str.replace('Z', '+00:00'))
        if ev_start.tzinfo is None:
            ev_start = LOCAL_TZ.localize(ev_start)

        ev_end = datetime.datetime.fromisoformat(ev_end_str.replace('Z', '+00:00'))
        if ev_end.tzinfo is None:
            ev_end = LOCAL_TZ.localize(ev_end)

        # Check overlap: (StartA < EndB) AND (EndA > StartB)
        if (prikker_start < ev_end) and (prikker_end > ev_start):
            return True  # Er is een conflict
    return False
