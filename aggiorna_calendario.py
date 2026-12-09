#!/usr/bin/env python3
"""Aggiorna le gare casalinghe di campionato e coppa nel calendario ICS."""
import re
import sys
import time as sleep_time
import unicodedata
import urllib.request
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path
from zoneinfo import ZoneInfo

ICS_FILE = Path(__file__).with_name('calendario-eventi.ics')
ROME = ZoneInfo('Europe/Rome')
TEAMS = {
    'NAPOLI': {
        'url': 'https://www.corrieredellosport.it/squadra/calcio/napoli/calendario/t459',
        'source': 'corriere', 'competitions': ['Serie A', 'Champions League', 'UEFA Champions League', 'Coppa Italia'],
        'location': 'STADIO DIEGO ARMANDO MARADONA, NAPOLI, ITALIA', 'aliases': ['Napoli']},
    'CASERTANA': {
        'url': 'https://www.corrieredellosport.it/squadra/calcio/casertana/calendario/t2478',
        'source': 'corriere', 'competitions': ['Serie C Girone C', 'Coppa Italia Serie C', 'Coppa Italia Lega Pro'],
        'location': 'STADIO ALBERTO PINTO, CASERTA, ITALY', 'aliases': ['Casertana']},
    'SAVOIA': {
        'url': 'https://www.corrieredellosport.it/squadra/calcio/savoia/calendario/t3629',
        'source': 'corriere', 'competitions': ['Serie C Girone C', 'Coppa Italia Serie C', 'Coppa Italia Lega Pro'],
        'location': 'STADIO ALFREDO GIRAUD, TORRE ANNUNZIATA, ITALIA', 'aliases': ['Savoia']},
    'JUVE STABIA': {
        'url': 'https://www.corrieredellosport.it/squadra/calcio/juve-stabia/calendario/t2184',
        'source': 'corriere', 'competitions': ['Serie B', 'Coppa Italia'],
        'location': 'STADIO ROMEO MENTI, CASTELLAMMARE DI STABIA, ITALY', 'aliases': ['Juve Stabia']},
    'PSA NAPOLI EST': {
        'url': 'https://www.legapallacanestro.com/serie-b/psa-napoli-est',
        'source': 'lnp', 'location': 'PALADENNERLEIN, NAPOLI, ITALIA',
        'aliases': ['PSA Napoli Est', 'PSA Basket Napoli', 'PSA Napoli', 'Skills4u Napoli Est'
],
}
ALIASES = {
    'internazionale ii': ['inter u23', 'inter ii', 'internazionale u23'],
    'cerignola': ['audace cerignola', 'audace cerig'],
    'fc sudtirol': ['sudtirol', 'südtirol'],
    'verona': ['hellas verona'],
    'psa napoli est': ['psa basket napoli', 'psa napoli', 'skills4u napoli est'],
}


def normalize(value):
    value = ''.join(c for c in unicodedata.normalize('NFKD', value) if not unicodedata.combining(c))
    return ' '.join(re.sub(r'[^a-z0-9]+', ' ', value.lower()).split())


def canonical(value):
    value = normalize(value)
    for main, variants in ALIASES.items():
        if value in {normalize(x) for x in [main, *variants]}:
            return normalize(main)
    return value


def equivalent(a, b):
    return canonical(a) == canonical(b)


def competition_name(value):
    value = normalize(value)
    if 'champions league' in value:
        return 'Champions League'
    if 'coppa italia serie c' in value or 'coppa italia lega pro' in value:
        return 'Coppa Italia Serie C'
    if 'coppa italia' in value:
        return 'Coppa Italia'
    if 'serie c' in value:
        return 'Serie C Girone C'
    if 'serie b nazionale' in value:
        return 'Serie B Nazionale'
    if value == 'serie b':
        return 'Serie B'
    if value == 'serie a':
        return 'Serie A'
    return None


class TextExtractor(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []

    def handle_data(self, data):
        text = ' '.join(data.split())
        if text:
            self.parts.append(text)


class TableExtractor(HTMLParser):
    def __init__(self):
        super().__init__()
        self.rows, self.row, self.cell = [], None, None

    def handle_starttag(self, tag, attrs):
        if tag == 'tr':
            self.row = []
        elif tag in ('td', 'th') and self.row is not None:
            self.cell = []

    def handle_data(self, data):
        if self.cell is not None:
            self.cell.append(data)

    def handle_endtag(self, tag):
        if tag in ('td', 'th') and self.cell is not None:
            self.row.append(' '.join(''.join(self.cell).split()))
            self.cell = None
        elif tag == 'tr' and self.row is not None:
            if self.row:
                self.rows.append(self.row)
            self.row = None


def fetch(url):
    request = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0 (compatible; CalendarUpdater/7.0)'})
    with urllib.request.urlopen(request, timeout=30) as response:
        return response.read().decode('utf-8', errors='replace')


def parse_corriere(html, team):
    parser = TextExtractor()
    parser.feed(html)
    lines = parser.parts
    allowed = {normalize(x) for x in team['competitions']}
    matches = []
    for i in range(len(lines) - 4):
        competition = lines[i].strip()
        if normalize(competition) not in allowed:
            continue
        date_match = re.search(r'(\d{2}\.\d{2}\.\d{4})', lines[i + 1])
        if not date_match:
            continue
        try:
            date = datetime.strptime(date_match.group(1), '%d.%m.%Y').date()
        except ValueError:
            continue
        home, time, away = (x.strip() for x in lines[i + 2:i + 5])
        if not re.fullmatch(r'(?:[01]\d|2[0-3]):[0-5]\d', time) or time in {'00:00', '01:00', '02:00'}:
            continue
        if normalize(home).startswith(('vincente ', 'semi finalist ')) or normalize(away).startswith(('vincente ', 'semi finalist ')):
            continue
        matches.append((date, time, home, away, competition_name(competition)))
    return matches


def parse_lnp(html):
    parser = TableExtractor()
    parser.feed(html)
    matches = []
    for row in parser.rows:
        for i, value in enumerate(row):
            found = re.search(r'(\d{2}/\d{2}/\d{4})\s+([01]\d|2[0-3]):([0-5]\d)', value)
            if not found or len(row) < i + 3:
                continue
            try:
                date = datetime.strptime(found.group(1), '%d/%m/%Y').date()
            except ValueError:
                continue
            time = found.group(2) + ':' + found.group(3)
            if time not in {'00:00', '01:00', '02:00'}:
                matches.append((date, time, row[i + 1], row[i + 2], 'Serie B Nazionale'))
            break
    return matches


EVENT_RE = re.compile(r'BEGIN:VEVENT\r?\n.*?\r?\nEND:VEVENT', re.S)


def field(event, name):
    found = re.search(r'^' + re.escape(name) + r':(.*)$', event, re.M)
    return found.group(1).strip() if found else ''


def summary_teams(summary):
    summary = re.sub(r'^(?:PARTITA|CALCIO)\s+', '', summary.strip(), flags=re.I)
    summary = re.sub(r'\s*[-–—]\s*(?:CHAMPIONS LEAGUE|COPPA ITALIA(?: SERIE C)?|SERIE [ABC](?: GIRONE C)?|SERIE B NAZIONALE)\s*$', '', summary, flags=re.I)
    parts = re.split(r'\s+VS\s+|\s+[-–—]\s+', summary, maxsplit=1, flags=re.I)
    return (parts[0].strip(), parts[1].strip()) if len(parts) == 2 else None


def managed_home(home):
    return any(any(equivalent(home, alias) for alias in team['aliases']) for team in TEAMS.values())


def event_competition(event):
    explicit = field(event, 'X-AUTO-COMPETITION')
    if explicit:
        return competition_name(explicit)
    for content in (field(event, 'SUMMARY'), field(event, 'DESCRIPTION')):
        for token in ('Coppa Italia Serie C', 'Coppa Italia Lega Pro', 'Champions League', 'Coppa Italia', 'Serie B Nazionale', 'Serie C Girone C', 'Serie A', 'Serie B'):
            if normalize(token) in normalize(content):
                return competition_name(token)
    return None


def event_key(event):
    teams = summary_teams(field(event, 'SUMMARY'))
    if not teams or not managed_home(teams[0]):
        return None
    return canonical(teams[0]), canonical(teams[1]), event_competition(event)


def utc_string(date, time, hours=0):
    hour, minute = map(int, time.split(':'))
    local = datetime(date.year, date.month, date.day, hour, minute, tzinfo=ROME) + timedelta(hours=hours)
    return local.astimezone(timezone.utc).strftime('%Y%m%dT%H%M%SZ')


def set_field(event, name, value):
    pattern = re.compile(r'^' + re.escape(name) + r':[^\r\n]*', re.M)
    if pattern.search(event):
        return pattern.sub(lambda _: name + ':' + value, event, count=1)
    return event.replace('END:VEVENT', name + ':' + value + '\nEND:VEVENT', 1)


def update_event(event, date, time, location, competition):
    for name, value in (
        ('DTSTART', utc_string(date, time)),
        ('DTEND', utc_string(date, time, 2)),
        ('LOCATION', location),
        ('X-AUTO-COMPETITION', competition),
    ):
        event = set_field(event, name, value)
    return event


def create_event(team_name, home, away, date, time, location, competition):
    uid = '-'.join([canonical(home).replace(' ', '-'), canonical(away).replace(' ', '-'), normalize(competition).replace(' ', '-'), date.isoformat()]) + '@firemonster16'
    title = f'{home.upper()} VS {away.upper()}'
    if competition in {'Champions League', 'Coppa Italia', 'Coppa Italia Serie C'}:
        title += f' - {competition.upper()}'
    return '\n'.join([
        'BEGIN:VEVENT', f'UID:{uid}', f'SUMMARY:{title}',
        f'DTSTART:{utc_string(date, time)}', f'DTEND:{utc_string(date, time, 2)}',
        f'LOCATION:{location}', f'DESCRIPTION:PARTITA IN CASA DEL {team_name} CONTRO {away.upper()} - {competition}',
        f'X-AUTO-TEAM:{team_name}', f'X-AUTO-COMPETITION:{competition}',
        'BEGIN:VALARM', 'ACTION:DISPLAY', f'DESCRIPTION:{title}', 'TRIGGER:-P1W',
        'END:VALARM', 'END:VEVENT',
    ])


def find_event_index(events, home, away, competition):
    pair = (canonical(home), canonical(away))
    exact = [i for i, event in enumerate(events) if event_key(event) == (*pair, competition)]
    if exact:
        return exact[0]
    # I vecchi eventi senza competizione possono essere riutilizzati soltanto
    # se sono univoci: mai confondere campionato e coppa contro lo stesso avversario.
    unknown = [i for i, event in enumerate(events) if event_key(event) == (*pair, None)]
    known = [i for i, event in enumerate(events) if (event_key(event) or ())[:2] == pair and event_competition(event)]
    if len(unknown) == 1 and not known:
        return unknown[0]
    return None


def main():
    original = ICS_FILE.read_text(encoding='utf-8')
    matches = list(EVENT_RE.finditer(original))
    if not matches or 'END:VCALENDAR' not in original:
        raise RuntimeError('Calendario ICS non valido o privo di eventi.')
    events = [m.group(0) for m in matches]
    modified, added, failures = [], [], []
    successes = 0
    for team_name, team in TEAMS.items():
        print(f'\nControllo {team_name}...', flush=True)
        home_matches = []
        for attempt in range(1, 4):
            try:
                html = fetch(team['url'])
                source_matches = parse_lnp(html) if team['source'] == 'lnp' else parse_corriere(html, team)
                home_matches = [m for m in source_matches if any(equivalent(m[2], alias) for alias in team['aliases'])]
                if not home_matches:
                    print(f'Tentativo {attempt}: HTML {len(html)} caratteri; {len(source_matches)} gare estratte; nessuna casalinga.', flush=True)
                    if team['source'] == 'lnp':
                        parser = TableExtractor()
                        parser.feed(html)
                        print(f'Righe tabella: {len(parser.rows)}; campione: {parser.rows[:5]!r}', flush=True)
                        print(f'Squadre estratte: {[(m[2], m[3]) for m in source_matches[:10]]!r}', flush=True)
                    raise ValueError('nessuna partita casalinga trovata')
                break
            except Exception as exc:
                print(f'Tentativo {attempt}/3: {exc}', flush=True)
                if attempt < 3:
                    sleep_time.sleep(2 * attempt)
        if not home_matches:
            failures.append(team_name)
            continue
        print(f'{len(home_matches)} partite casalinghe trovate', flush=True)
        # Lavora su una copia: nessuna modifica parziale se la squadra fallisce.
        trial = events.copy()
        local_added, local_modified = [], []
        try:
            unique = {}
            for match in home_matches:
                date, time, home, away, competition = match
                key = (canonical(home), canonical(away), competition)
                if key in unique and unique[key] != match:
                    raise ValueError(f'Gare ambigue per {key}: verifica manuale necessaria')
                unique[key] = match
            for date, time, home, away, competition in unique.values():
                index = find_event_index(trial, home, away, competition)
                label = f'{home} - {away}: {date:%d/%m/%Y} {time} ({competition})'
                if index is None:
                    trial.append(create_event(team_name, home, away, date, time, team['location'], competition))
                    local_added.append(label)
                else:
                    updated = update_event(trial[index], date, time, team['location'], competition)
                    if updated != trial[index]:
                        trial[index] = updated
                        local_modified.append(label)
        except Exception as exc:
            failures.append(team_name)
            print(f'ERRORE {team_name}: {exc}', flush=True)
            continue
        events = trial
        added.extend(local_added)
        modified.extend(local_modified)
        successes += 1
    if not successes:
        print('Nessuna fonte valida: calendario invariato.', file=sys.stderr)
        return 1
    for failure in failures:
        print(f'::warning::{failure}: fonte non utilizzabile; eventi esistenti conservati.')
    # Non eliminare automaticamente eventi preesistenti: potrebbero essere
    # gare distinte della stessa competizione o appartenere a stagioni diverse.
    removed = []
    prefix = original[:matches[0].start()]
    suffix = original[matches[-1].end():]
    output = prefix.rstrip('\r\n') + '\n' + '\n'.join(events) + '\n' + suffix.lstrip('\r\n')
    if (modified or added) and output != original:
        ICS_FILE.write_text(output, encoding='utf-8', newline='\n')
        print('\nCALENDARIO AGGIORNATO')
    else:
        print('\nNessuna modifica necessaria.')
    for label, items in [('RIMOSSO DUPLICATO', removed), ('MODIFICATA', modified), ('AGGIUNTA', added)]:
        for item in items:
            print(f'{label}: {item}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
