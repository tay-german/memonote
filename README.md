# MemoNote desktop

MemoNote unisce in una sola applicazione Scrivener e MemoRepetition. Offre
binder gerarchico, capitoli, appunti, sinossi, editor, dettatura e narrazione,
più una modalità dedicata alla memorizzazione. Su macOS gira in una finestra
Cocoa autonoma e non richiede un browser esterno.

## Modalità MemoRepetition

Apri un documento dal Binder e premi **MemoRepetition** nella barra superiore.
Il testo viene diviso in unità e rimane la sola sorgente dei contenuti: le
modifiche alle unità aggiornano anche il documento nell'editor.

Sono incluse:

- sei motori indipendenti per Poesia, Corano/Hifz, Testo/Discorso,
  Scientifico/Concettuale, Matematica e Lingue straniere;
- sequenze specifiche: linking e cumulativa per i testi verbatim, ayah e rabt
  per Hifz, richiamo e auto-spiegazione per i concetti, worked examples e
  fading per matematica, input/imitazione/produzione/transfer per le lingue;
- presentazione separata in modalità Normale, Loop continuo o Sonno, con scelta
  fra audio + testo e solo audio;
- modifica diretta dell'unità nel player, taglio al cursore e unione con le unità vicine;
- velocità indipendente dall'algoritmo, ripetizioni per fase e pause regolabili;
- rotella dedicata alle impostazioni vocali e volume generale separato nella barra;
- evidenziazione della parola durante la voce neurale;
- registrazione della propria voce, divisione sulle pause e riproduzione per unità;
- valutazione Facile/Medio/Difficile limitata alla sessione corrente;
- salvataggio di progressi e impostazioni dentro lo stesso documento del Binder.

### Scegliere la porzione da studiare

Sopra i numeri delle unità ci sono due campi: **Studia dall'unità … alla …**.
Servono a lavorare su un pezzo per volta: dalla 4 alla 6, dalla 9 alla 11, e
così via. Il pulsante **Tutto il testo** rimette l'intero documento.

Senza una fine ogni sessione tirerebbe avanti fino all'ultima unità del
documento, e su un testo lungo il primo passo «testo completo» sarebbe
impraticabile. La porzione vale per tutte le modalità e viene salvata nel
documento.

### Modalità di apprendimento

Il pulsante in alto nel pannello sceglie il motore adatto al contenuto: Poesia,
Corano/Hifz, Testo/Discorso, Scientifico, Matematica, Lingua e Personalizzato.
Ogni motore ha una sequenza propria e parametri propri; le ripetizioni sono
sempre configurabili. Con `?debug=1` nell'indirizzo il pannello mostra la
sequenza esatta che verrà eseguita.

Nel modo **Personalizzato** la sequenza si scrive a mano: `A` è un'unità, `AB`
(o `A+B`) sono due unità insieme, `×N` sono le ripetizioni, `FULL` è tutta la
porzione e `?` davanti chiede il richiamo a testo nascosto. Esempio:
`FULL A×3 B×3 AB×2 C×3 BC×2 ?ABC`.

In Poesia, Corano e Testo la valutazione **Difficile** durante un collegamento
ripete subito la sola coppia che è saltata, senza tornare alla prima unità.

Calendario, notifiche e ripasso a distanza di giorni non fanno parte di questa
funzione: riguardano un modulo separato.

Questa versione non contiene spaced repetition, calendario, notifiche,
scheduling giornaliero, SM-2 o FSRS. Le fonti e i limiti metodologici sono
documentati in [docs/learning-methods-sources.md](docs/learning-methods-sources.md).

Per vedere la sequenza esatta prodotta dal motore durante lo sviluppo, apri
l'app con `?debug=1` oppure imposta `localStorage["memonote.debug"] = "1"`.

## Importazione documenti

Il pulsante **Importa** crea un documento nel Binder per ogni file selezionato.
Sono supportati PDF con testo selezionabile, TXT, Markdown, CSV, JSON, XML,
HTML, DOCX, DOC, RTF, ODT ed EPUB. I PDF composti soltanto da immagini
richiedono prima un passaggio OCR.

## Registrazione e trascrizione

Il pulsante **Registra** permette di registrare dal microfono oppure scegliere
un file audio esistente. La trascrizione viene eseguita localmente con Whisper
e inserita nel punto corrente dell'editor. Il modello predefinito è `base` e
viene conservato in `~/Library/Caches/MemoNote/whisper`; può essere cambiato
impostando la variabile `MEMONOTE_WHISPER_MODEL`.

La versione distribuita contiene Python e tutte le dipendenze. Chi la scarica
deve solo trascinare `MemoNote.app` in Applicazioni e avviarla.

## Installazione

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## Avvio in sviluppo

```bash
python3 app.py
```

## Usarla dal telefono o dal tablet

L'interfaccia si adatta a schermi da 360 px in su: la barra strumenti diventa a
sole icone, il Binder si apre sopra il contenuto invece di rubare una colonna, i
comandi crescono a 44 px per il dito e i numeri delle unità diventano una riga
che scorre, con quello in corso sempre al centro.

Non esiste ancora un'app da installare su Android o iPhone. Per usarla dal
telefono oggi serve il computer acceso sulla stessa rete Wi-Fi:

```bash
MEMONOTE_HOST=0.0.0.0 python3 app.py
```

Poi sul telefono apri `http://INDIRIZZO-DEL-COMPUTER:8877` (lo trovi con
`ipconfig getifaddr en0`). In Chrome, *Aggiungi a schermata Home* la fa partire
a schermo intero come un'app.

> **Attenzione:** con `MEMONOTE_HOST=0.0.0.0` chiunque sia sulla stessa rete può
> leggere e riscrivere i tuoi testi. Usalo solo su una rete di cui ti fidi. Senza
> quella variabile il server resta raggiungibile solo dal computer.

## Test

```bash
.venv/bin/python -m unittest discover -s tests -t .
```

I test girano su cartelle temporanee: non leggono il tuo archivio e non scrivono
nel log dell'app.

Verifica end-to-end nel browser, facoltativa. Richiede `pip install playwright`
e `playwright install chromium`, e un server già avviato. Usa una cartella dati
separata, così non tocca il Binder reale:

```bash
MEMONOTE_DATA_DIR=/tmp/memonote-test MEMONOTE_CACHE_DIR=/tmp/memonote-test-cache \
  python3 -c "import app; app.ServerLocale(('127.0.0.1', 8878), app.Handler).serve_forever()" &
MEMONOTE_VERIFY_URL=http://127.0.0.1:8878/ python3 tests/verify_live_ui.py
```

## Creazione app Mac

```bash
python3 -m PyInstaller --noconfirm --clean MemoNote.spec
```

Output: `dist/MemoNote.app`.

## Dove finiscono i tuoi dati

Al primo avvio MemoNote chiede **dove tenere l'archivio**, con un dialogo
nativo. Il valore proposto è `~/Documents/MemoNote`. Su macOS il permesso di
accesso non viene chiesto dall'app: lo chiede il sistema la prima volta che la
cartella scelta viene toccata.

Dentro quella cartella c'è tutto quello che non si può ricreare:

```
MemoNote/
├── binder.json        testi, capitoli e progressi di memorizzazione
└── registrazioni/     la tua voce, un file per documento
```

Copiare quella cartella è un backup completo. Il percorso scelto è ricordato in
`~/Library/Application Support/MemoNote/config.json`, che è solo un puntatore.

Se avevi già dei dati, al primo avvio vengono **copiati** nella nuova cartella:
l'originale resta dov'era, non viene spostato né cancellato. Le registrazioni
fatte con le versioni precedenti erano nel browser interno e vengono trasferite
su disco appena le riascolti.

Restano fuori dall'archivio, perché si ricreano da sole: cache audio, log e il
modello Whisper.

Al primo avvio MemoNote copia anche il Binder esistente di Scrivener, senza
modificarne l'originale.

## Narratore da riga di comando

```bash
python3 narra.py storia.txt storia.mp3
```

Voce di default: `it-IT-IsabellaNeural`, letta al -10% di velocità. Le altre si scelgono
con `--voce`, o dalla rotella Voce nell'app.

## Cambiare voce

```bash
python3 narra.py storia.txt storia.mp3 --voce it-IT-DiegoNeural
```

## Voci italiane disponibili

```bash
edge-tts --list-voices | grep it-IT
```

Al momento: `it-IT-IsabellaNeural`, `it-IT-DiegoNeural`, `it-IT-ElsaNeural`,
`it-IT-GiuseppeMultilingualNeural`.
