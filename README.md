# Poll Autofiller (Datumprikker, Timeful & LettuceMeet)

Dit script vult automatisch polls in op [Datumprikker](https://datumprikker.nl/), [Timeful](https://timeful.app/) en [LettuceMeet](https://lettucemeet.com/) op basis van je beschikbaarheid in Google Calendar. Het maakt gebruik van Selenium voor browserinteractie en de Google Calendar API om overlappende afspraken te detecteren.

## Vereisten

- Een ondersteunde browser geïnstalleerd op je systeem (bijv. Google Chrome, Mozilla Firefox, Microsoft Edge, Chromium of Brave).
- Python 3.x geïnstalleerd.

## Installatie & Configuratie

1. **Repository clonen of downloaden**:
   Zorg dat alle bestanden in dezelfde map staan.
2. **Google Calendar API Credentials**:
   - Ga naar de [Google Cloud Console](https://console.cloud.google.com/).
   - Maak een project aan en schakel de **Google Calendar API** in.
   - Maak OAuth 2.0 Client ID inloggegevens aan (Desktop App).
   - Download het JSON-bestand, noem het `credentials.json`, en plaats dit in de hoofdmap van het project.

## Het script gebruiken

1. Open je terminal in de projectmap.
2. Start het hoofdscript:
   ```bash
   python script.py
   ```
3. Kies in het terminalmenu welke website je wilt invullen:
   - **1) Datumprikker (datumprikker.nl)**
   - **2) Timeful (timeful.app)**
   - **3) LettuceMeet (lettucemeet.com)**
   - **4) Afsluiten**
4. Voer in de terminal de URL van de poll, je naam en je e-mailadres in.
5. **Eerste keer inloggen**: De eerste keer opent een browserscherm om in te loggen bij Google en leestoegang te verlenen tot je agenda. Dit genereert een `token.json` bestand zodat je niet telkens opnieuw hoeft in te loggen.
6. **Agenda's selecteren**: Je krijgt in de terminal een genummerde lijst van al je Google Calendar-agenda's te zien. Kies één of meerdere agenda's om mee te nemen (bijv. `1, 2, 3`, `1-3`, `alle`, of druk op **Enter** voor de standaardselectie).
7. Het script start automatisch een geïnstalleerde browser, leest de voorgestelde datums/tijdsloten uit, checkt de gekozen agenda's op conflicten en vult je beschikbaarheid in.
8. De browser blijft openstaan zodat je de ingevulde gegevens kunt controleren. Druk op **Enter** in de terminal om af te ronden en de browser te sluiten.

## Structuur van de bestanden

- **`script.py`**: Het centrale startpunt met het interactieve terminal keuzemenu.
- **`datumprikker-script.py` / `datumprikker_script.py`**: Bevat de specifieke logica voor het invullen van Datumprikker.
- **`timeful-script.py` / `timeful_script.py`**: Bevat de specifieke logica voor het invullen van Timeful (via Timeful Plugin API en DOM).
- **`lettucemeet-script.py` / `lettucemeet_script.py`**: Bevat de specifieke logica voor het invullen van LettuceMeet (via de LettuceMeet GraphQL API).
- **`browser_utils.py`**: Gedeelde browserdetectie en WebDriver configuratie voor Chrome, Firefox, Edge, Brave, Chromium en Safari.
- **`calendar_integration.py`**: Beheert authenticatie met Google Calendar, laat je interactief één of meerdere agenda's kiezen in de terminal, en detecteert tijdconflicten (`check_conflict`).
- **`parser.py`**: Converteert Nederlandse datumaanduidingen naar datetime-objecten.
- **`update_dependencies.py`**: Controleert en installeert automatisch eventuele ontbrekende Python packages.
