#!/usr/bin/env python3
"""MemoNote: editor Scrivener e memorizzazione tramite ripetizione nello stesso desktop.

Nessun account e nessun servizio a pagamento. La sintesi neurale usa soltanto
l'endpoint pubblico di edge-tts; documenti, progressi e registrazioni restano
sul dispositivo.
"""
import asyncio
import io
import json
import logging
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import uuid
import zipfile
from html.parser import HTMLParser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock, Thread
from urllib.parse import parse_qs
from xml.etree import ElementTree

import edge_tts

from learning_modes import (
    available_modes,
    build_learning_plan,
    build_reinforcement,
    default_parameters,
    segment_content,
)

SIMBOLI_NON_LEGGIBILI = re.compile(r"[#*_`~^]+")

VOCI = {
    # Stesso catalogo neurale esposto dalla modalità Ascolta di Memo
    # (http://localhost:4180/?view=listen).
    "fr": (
        {"id": "fr-FR-EloiseNeural", "nome": "Eloise", "genere": "donna"},
        {"id": "fr-FR-DeniseNeural", "nome": "Denise", "genere": "donna"},
        {"id": "fr-FR-HenriNeural", "nome": "Henri", "genere": "uomo"},
        {"id": "fr-FR-VivienneMultilingualNeural", "nome": "Vivienne", "genere": "donna"},
    ),
    "it": (
        {"id": "it-IT-IsabellaNeural", "nome": "Isabella", "genere": "donna"},
        {"id": "it-IT-ElsaNeural", "nome": "Elsa", "genere": "donna"},
        {"id": "it-IT-DiegoNeural", "nome": "Diego", "genere": "uomo"},
    ),
    "en": (
        {"id": "en-US-AnaNeural", "nome": "Ana (USA)", "genere": "donna"},
        {"id": "en-US-JennyNeural", "nome": "Jenny (USA)", "genere": "donna"},
        {"id": "en-GB-SoniaNeural", "nome": "Sonia (UK)", "genere": "donna"},
        {"id": "en-US-GuyNeural", "nome": "Guy (USA)", "genere": "uomo"},
    ),
    "ru": (
        {"id": "ru-RU-SvetlanaNeural", "nome": "Svetlana", "genere": "donna"},
        {"id": "ru-RU-DmitryNeural", "nome": "Dmitry", "genere": "uomo"},
    ),
    "ar": (
        {"id": "ar-SA-ZariyahNeural", "nome": "Zariyah (Arabia Saudita)", "genere": "donna"},
        {"id": "ar-EG-SalmaNeural", "nome": "Salma (Egitto)", "genere": "donna"},
        {"id": "ar-SA-HamedNeural", "nome": "Hamed (Arabia Saudita)", "genere": "uomo"},
    ),
    "es": (
        {"id": "es-ES-ElviraNeural", "nome": "Elvira", "genere": "donna"},
        {"id": "es-ES-AlvaroNeural", "nome": "Alvaro", "genere": "uomo"},
    ),
    # Le lingue già presenti in Scrivener restano disponibili.
    "de": (
        {"id": "de-DE-KatjaNeural", "nome": "Katja", "genere": "donna"},
        {"id": "de-DE-ConradNeural", "nome": "Conrad", "genere": "uomo"},
    ),
    "pt": (
        {"id": "pt-PT-RaquelNeural", "nome": "Raquel", "genere": "donna"},
        {"id": "pt-PT-DuarteNeural", "nome": "Duarte", "genere": "uomo"},
    ),
    "el": (
        {"id": "el-GR-AthinaNeural", "nome": "Athina", "genere": "donna"},
        {"id": "el-GR-NestorasNeural", "nome": "Nestoras", "genere": "uomo"},
    ),
}

APP_NAME = "MemoNote"
PORTA_LOCALE = int(os.environ.get("MEMONOTE_PORT", "8877"))
# Di norma il server è raggiungibile solo da questo computer. Con
# MEMONOTE_HOST=0.0.0.0 si apre alla rete locale per usare MemoNote dal telefono:
# chi è sulla stessa rete può però leggere e riscrivere i testi, quindi resta
# una scelta esplicita e mai il comportamento predefinito.
HOST_LOCALE = os.environ.get("MEMONOTE_HOST", "127.0.0.1")
MAX_DOCUMENTO_BYTES = 50 * 1024 * 1024
MAX_AUDIO_BYTES = 100 * 1024 * 1024
WHISPER_MODEL = os.environ.get(
    "MEMONOTE_WHISPER_MODEL",
    os.environ.get("SCRIVENER_WHISPER_MODEL", "base"),
)
FORMATI_IMPORTABILI = {
    ".txt", ".md", ".markdown", ".csv", ".log", ".json", ".xml",
    ".html", ".htm", ".pdf", ".docx", ".doc", ".rtf", ".odt", ".epub",
}


def _directory_utente(tipo):
    """Restituisce una cartella scrivibile e nativa per dati, cache e log."""
    variabili = {
        "dati": "MEMONOTE_DATA_DIR",
        "cache": "MEMONOTE_CACHE_DIR",
        "log": "MEMONOTE_LOG_DIR",
    }
    override = os.environ.get(variabili[tipo])
    if override:
        directory = Path(override).expanduser().resolve()
        directory.mkdir(parents=True, exist_ok=True)
        return directory
    home_utente = Path.home()
    if sys.platform == "darwin":
        radici = {
            "dati": home_utente / "Library" / "Application Support",
            "cache": home_utente / "Library" / "Caches",
            "log": home_utente / "Library" / "Logs",
        }
    elif sys.platform == "win32":
        appdata = Path(os.environ.get("APPDATA", home_utente / "AppData" / "Roaming"))
        local_appdata = Path(os.environ.get("LOCALAPPDATA", appdata))
        radici = {"dati": appdata, "cache": local_appdata, "log": local_appdata}
    else:
        radici = {
            "dati": Path(os.environ.get("XDG_DATA_HOME", home_utente / ".local" / "share")),
            "cache": Path(os.environ.get("XDG_CACHE_HOME", home_utente / ".cache")),
            "log": Path(os.environ.get("XDG_STATE_HOME", home_utente / ".local" / "state")),
        }
    directory = radici[tipo] / APP_NAME
    directory.mkdir(parents=True, exist_ok=True)
    return directory


DATA_DIR = _directory_utente("dati")
CACHE_DIR = _directory_utente("cache")
LOG_DIR = _directory_utente("log")
VOCE_MP3 = CACHE_DIR / "voce.mp3"
SCRIVENER_BINDER_JSON = DATA_DIR.parent / "Scrivener" / "binder.json"
BINDER_LOCK = Lock()

# Archivio: l'unica cartella che contiene quello che l'utente perderebbe per
# sempre, cioè testi, progressi e registrazioni. Cache, log e modelli restano
# fuori perché si ricreano da soli. La cartella la sceglie l'utente al primo
# avvio; il percorso scelto vive in config.json, che è solo un puntatore.
CONFIG_JSON = DATA_DIR / "config.json"
# Nei test MEMONOTE_DATA_DIR è già isolata: non si tocca la cartella Documenti.
ARCHIVIO_PREDEFINITO = (
    DATA_DIR if os.environ.get("MEMONOTE_DATA_DIR")
    else Path.home() / "Documents" / APP_NAME
)


def leggi_config():
    if CONFIG_JSON.exists():
        try:
            with open(CONFIG_JSON, encoding="utf-8") as f:
                dati = json.load(f)
            if isinstance(dati, dict):
                return dati
        except (json.JSONDecodeError, OSError, UnicodeDecodeError):
            pass  # Serve all'import, prima che LOGGER esista: config rotta = default.
    return {}


def scrivi_config(dati):
    CONFIG_JSON.parent.mkdir(parents=True, exist_ok=True)
    with open(CONFIG_JSON, "w", encoding="utf-8") as f:
        json.dump(dati, f, ensure_ascii=False, indent=2)


def archivio_scelto():
    """Cartella dell'archivio: variabile d'ambiente, poi scelta salvata, poi default."""
    override = os.environ.get("MEMONOTE_ARCHIVIO_DIR")
    if override:
        return Path(override).expanduser()
    salvato = leggi_config().get("archivio")
    return Path(salvato).expanduser() if salvato else ARCHIVIO_PREDEFINITO


def archivio_confermato():
    """True se l'utente ha già scelto la cartella: altrimenti va chiesta."""
    return bool(
        os.environ.get("MEMONOTE_ARCHIVIO_DIR") or leggi_config().get("archivio")
    )


def usa_archivio(cartella, ricorda=True):
    """Punta l'app su una cartella e ci porta dentro i dati già esistenti.

    I dati vecchi vengono **copiati**, mai spostati: se qualcosa va storto
    l'originale resta dov'era.
    """
    global ARCHIVIO_DIR, BINDER_JSON, REGISTRAZIONI_DIR
    cartella = Path(cartella).expanduser()
    cartella.mkdir(parents=True, exist_ok=True)
    ARCHIVIO_DIR = cartella
    BINDER_JSON = cartella / "binder.json"
    REGISTRAZIONI_DIR = cartella / "registrazioni"
    REGISTRAZIONI_DIR.mkdir(parents=True, exist_ok=True)
    vecchio = DATA_DIR / "binder.json"
    if not BINDER_JSON.exists() and vecchio.exists() and vecchio != BINDER_JSON:
        shutil.copy2(vecchio, BINDER_JSON)
        LOGGER.info("archivio_migrato", extra={"percorso": str(BINDER_JSON)})
    if ricorda:
        scrivi_config({**leggi_config(), "archivio": str(cartella)})
    return cartella


# Finché l'utente non ha scelto, si resta esattamente dov'erano i dati prima:
# nessun file si sposta e nessuna cartella nasce senza il suo consenso.
ARCHIVIO_DIR = archivio_scelto() if archivio_confermato() else DATA_DIR
BINDER_JSON = ARCHIVIO_DIR / "binder.json"
REGISTRAZIONI_DIR = ARCHIVIO_DIR / "registrazioni"


def origine_estranea(richiesta):
    """Una pagina web aperta nel browser non deve poter scrivere qui.

    Il server ascolta su 127.0.0.1, ma qualunque sito visitato mentre MemoNote è
    aperta potrebbe altrimenti riscrivere il Binder con una POST.
    """
    intestazioni = getattr(richiesta, "headers", None) or {}
    origine = intestazioni.get("Origin")
    if not origine:
        return False  # la finestra dell'app e gli strumenti locali non lo mandano
    # Stessa origine = stesso indirizzo con cui la pagina è stata aperta. Vale sia
    # da questo computer sia dal telefono in rete locale, e blocca comunque un
    # sito esterno, che manderebbe un Origin diverso dall'Host richiesto.
    ospite = intestazioni.get("Host")
    if ospite and origine in (f"http://{ospite}", f"https://{ospite}"):
        return False
    server = getattr(richiesta, "server", None)
    porta = server.server_address[1] if server else PORTA_LOCALE
    return origine not in (f"http://127.0.0.1:{porta}", f"http://localhost:{porta}")


def percorso_registrazione(documento):
    """File audio di un documento. None se l'id non è un id, per non uscire dalla cartella."""
    identificativo = str(documento or "")
    if not identificativo or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", identificativo):
        return None
    return REGISTRAZIONI_DIR / f"{identificativo}.webm"


class JsonFormatter(logging.Formatter):
    def format(self, record):
        evento = {
            "timestamp": self.formatTime(record, "%Y-%m-%dT%H:%M:%S"),
            "livello": record.levelname,
            "logger": record.name,
            "messaggio": record.getMessage(),
        }
        for chiave in ("richiesta", "percorso", "voce", "lingua"):
            if hasattr(record, chiave):
                evento[chiave] = getattr(record, chiave)
        if record.exc_info:
            evento["errore"] = self.formatException(record.exc_info)
        return json.dumps(evento, ensure_ascii=False)


LOGGER = logging.getLogger("memonote")
if not LOGGER.handlers:
    gestore_log = logging.FileHandler(LOG_DIR / "memonote.log", encoding="utf-8")
    gestore_log.setFormatter(JsonFormatter())
    LOGGER.addHandler(gestore_log)
    LOGGER.setLevel(logging.INFO)

PROGRESSO = {"fatto": 0, "totale": 1}


def _id():
    return uuid.uuid4().hex[:8]


def leggi_binder():
    if BINDER_JSON.exists():
        with open(BINDER_JSON, encoding="utf-8") as f:
            return json.load(f)
    # Al primo avvio partiamo da una copia dei documenti di Scrivener. Il file
    # originale non viene mai scritto da MemoNote.
    if SCRIVENER_BINDER_JSON.exists():
        with open(SCRIVENER_BINDER_JSON, encoding="utf-8") as f:
            dati = json.load(f)
        scrivi_binder(dati)
        LOGGER.info("binder_scrivener_importato")
        return dati
    return {
        "items": [
            {
                "id": _id(), "tipo": "cartella", "nome": "Progetto",
                "figli": [
                    {"id": _id(), "tipo": "cartella", "nome": "Capitoli", "figli": [
                        {"id": _id(), "tipo": "documento", "nome": "Capitolo 1", "testo": ""},
                        {"id": _id(), "tipo": "documento", "nome": "Capitolo 2", "testo": ""},
                    ]},
                    {"id": _id(), "tipo": "cartella", "nome": "Appunti", "figli": []},
                    {"id": _id(), "tipo": "documento", "nome": "Sinossi", "testo": ""},
                ],
            },
            {"id": _id(), "tipo": "cartella", "nome": "Cestino", "figli": []},
        ],
        "attivo": None,
    }


def scrivi_binder(dati):
    file_temporaneo = BINDER_JSON.with_name(
        f".{BINDER_JSON.stem}-{uuid.uuid4().hex}.tmp"
    )
    with BINDER_LOCK:
        try:
            with open(file_temporaneo, "w", encoding="utf-8") as f:
                json.dump(dati, f, ensure_ascii=False, indent=2)
                f.flush()
                os.fsync(f.fileno())
            os.replace(file_temporaneo, BINDER_JSON)
        finally:
            file_temporaneo.unlink(missing_ok=True)


def trova_item(items, id_item):
    for item in items:
        if item["id"] == id_item:
            return item
        if item.get("tipo") == "cartella":
            trovato = trova_item(item.get("figli", []), id_item)
            if trovato:
                return trovato
    return None


def trova_padre(items, id_item, padre=None):
    for item in items:
        if item["id"] == id_item:
            return padre
        if item.get("tipo") == "cartella":
            trovato = trova_padre(item.get("figli", []), id_item, item)
            if trovato is not None or item["id"] == id_item:
                return trovato
    return None


async def genera_con_tempi(testo_pulito, voce, mp3_path, rate, pitch):
    parole = []
    PROGRESSO["totale"] = max(len(testo_pulito.split()), 1)
    PROGRESSO["fatto"] = 0
    comunicazione = edge_tts.Communicate(testo_pulito, voce, boundary="WordBoundary", rate=rate, pitch=pitch)
    percorso_finale = Path(mp3_path)
    percorso_temporaneo = percorso_finale.with_name(
        f".{percorso_finale.stem}-{uuid.uuid4().hex}.tmp"
    )
    try:
        with open(percorso_temporaneo, "wb") as f:
            async for pezzo in comunicazione.stream():
                if pezzo["type"] == "audio":
                    f.write(pezzo["data"])
                elif pezzo["type"] == "WordBoundary":
                    parole.append({
                        "inizio": pezzo["offset"] / 10_000_000,
                        "fine": (pezzo["offset"] + pezzo["duration"]) / 10_000_000,
                        "testo": pezzo["text"],
                    })
                    PROGRESSO["fatto"] += 1
            f.flush()
            os.fsync(f.fileno())
        if not percorso_temporaneo.stat().st_size:
            raise RuntimeError("Il motore vocale ha prodotto un file vuoto")
        os.replace(percorso_temporaneo, percorso_finale)
    finally:
        percorso_temporaneo.unlink(missing_ok=True)
    PROGRESSO["fatto"] = PROGRESSO["totale"]
    return parole


def mappa_posizioni(testo_originale, parole):
    pos = 0
    for p in parole:
        i = testo_originale.find(p["testo"], pos)
        if i == -1:
            i = pos
        p["da"] = i
        p["a"] = i + len(p["testo"])
        pos = p["a"]
    return parole


def scegli_voce(lingua, voce_richiesta, genere):
    """Convalida la voce richiesta e sceglie un fallback coerente col genere."""
    catalogo = VOCI.get(lingua, VOCI["it"])
    voce = next((item for item in catalogo if item["id"] == voce_richiesta), None)
    if voce:
        return voce["id"]
    categoria = "uomo" if genere < 50 else "donna"
    fallback = next((item for item in catalogo if item["genere"] == categoria), catalogo[0])
    return fallback["id"]


class EstrattoreHTML(HTMLParser):
    """Converte HTML leggibile in testo preservando i blocchi principali."""

    BLOCCHI = {"p", "div", "article", "section", "header", "footer", "li", "br", "h1", "h2", "h3", "h4", "h5", "h6"}
    IGNORATI = {"script", "style", "noscript", "svg"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parti = []
        self.profondita_ignorata = 0

    def handle_starttag(self, tag, attrs):
        if tag in self.IGNORATI:
            self.profondita_ignorata += 1
        elif not self.profondita_ignorata and tag in self.BLOCCHI:
            self.parti.append("\n")

    def handle_endtag(self, tag):
        if tag in self.IGNORATI and self.profondita_ignorata:
            self.profondita_ignorata -= 1
        elif not self.profondita_ignorata and tag in self.BLOCCHI:
            self.parti.append("\n")

    def handle_data(self, data):
        if not self.profondita_ignorata:
            self.parti.append(data)

    def testo(self):
        return normalizza_testo("".join(self.parti))


def normalizza_testo(testo):
    testo = testo.replace("\r\n", "\n").replace("\r", "\n").replace("\x00", "")
    testo = re.sub(r"[ \t]+\n", "\n", testo)
    testo = re.sub(r"\n[ \t]+", "\n", testo)
    testo = re.sub(r"\n{3,}", "\n\n", testo)
    return testo.strip()


def dividi_unita_memorepetition(testo, lunghezza_massima=240, personalizzata=False):
    """Divide il testo in unità brevi, preservando frasi e ritorni a capo."""
    sorgente = normalizza_testo(str(testo or ""))
    if not sorgente:
        return []
    if personalizzata:
        return [parte.strip() for parte in sorgente.split("*") if parte.strip()]

    risultato = []
    blocchi = re.split(r"\n+", sorgente)
    for blocco in blocchi:
        frasi = re.findall(r"[^.!?。！？]+[.!?。！？]+|[^.!?。！？]+$", blocco)
        accumulo = ""
        for frase in frasi:
            frase = frase.strip()
            if not frase:
                continue
            candidato = f"{accumulo} {frase}".strip()
            if accumulo and len(candidato) > lunghezza_massima:
                risultato.append(accumulo)
                accumulo = frase
            else:
                accumulo = candidato
        if accumulo:
            risultato.append(accumulo)
    return risultato


def crea_piano_memorepetition(numero_unita, modalita="cumulativa", ripetizioni=4, corrente=0):
    """Crea un piano deterministico usato dalla modalità MemoRepetition."""
    totale = max(0, int(numero_unita))
    if not totale:
        return []
    ripetizioni = max(1, int(ripetizioni))
    corrente = max(0, min(int(corrente), totale - 1))

    if modalita == "cumulativa":
        piano = []
        for fine in range(corrente, totale):
            gruppo = list(range(corrente, fine + 1))
            piano.extend([gruppo] * ripetizioni)
            if fine > corrente:
                piano.extend([[fine]] * ripetizioni)
        return piano
    if modalita == "scorrevole":
        gruppi = [[i, i + 1] for i in range(corrente, totale - 1)] or [[corrente]]
        return [gruppo for gruppo in gruppi for _ in range(ripetizioni)]
    if modalita == "mirata":
        return [[corrente] for _ in range(ripetizioni)]
    return [[indice] for indice in range(corrente, totale)]


def decodifica_testo(dati):
    for codifica in ("utf-8-sig", "utf-16", "utf-16-le", "utf-16-be", "cp1252"):
        try:
            return dati.decode(codifica)
        except UnicodeDecodeError:
            continue
    return dati.decode("utf-8", errors="replace")


def testo_da_xml_documento(dati, tipo):
    percorso = "word/document.xml" if tipo == ".docx" else "content.xml"
    with zipfile.ZipFile(io.BytesIO(dati)) as archivio:
        radice = ElementTree.fromstring(archivio.read(percorso))
    paragrafi = []
    nomi_paragrafo = {"p"} if tipo == ".docx" else {"p", "h"}
    for elemento in radice.iter():
        if elemento.tag.rsplit("}", 1)[-1] not in nomi_paragrafo:
            continue
        testo = "".join(elemento.itertext()).strip()
        if testo:
            paragrafi.append(testo)
    return normalizza_testo("\n\n".join(paragrafi))


def testo_da_epub(dati):
    parti = []
    with zipfile.ZipFile(io.BytesIO(dati)) as archivio:
        pagine = sorted(
            nome for nome in archivio.namelist()
            if nome.lower().endswith((".xhtml", ".html", ".htm"))
        )
        for pagina in pagine:
            estrattore = EstrattoreHTML()
            estrattore.feed(decodifica_testo(archivio.read(pagina)))
            if estrattore.testo():
                parti.append(estrattore.testo())
    return normalizza_testo("\n\n".join(parti))


def testo_con_textutil(dati, estensione):
    textutil = shutil.which("textutil") or "/usr/bin/textutil"
    if not Path(textutil).exists():
        raise ValueError(f"Il convertitore per {estensione} non è disponibile")
    formato = estensione.removeprefix(".")
    risultato = subprocess.run(
        [textutil, "-convert", "txt", "-stdin", "-stdout", "-format", formato],
        input=dati,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=60,
        check=False,
    )
    if risultato.returncode:
        dettaglio = risultato.stderr.decode(errors="replace").strip()
        raise ValueError(dettaglio or f"Impossibile convertire il file {estensione}")
    return normalizza_testo(decodifica_testo(risultato.stdout))


def estrai_testo_documento(nome_file, dati):
    nome_sicuro = Path(nome_file).name
    estensione = Path(nome_sicuro).suffix.lower()
    if estensione not in FORMATI_IMPORTABILI:
        supportati = ", ".join(sorted(FORMATI_IMPORTABILI))
        raise ValueError(f"Formato {estensione or 'sconosciuto'} non supportato. Usa: {supportati}")
    if not dati:
        raise ValueError("Il file è vuoto")

    if estensione in {".txt", ".md", ".markdown", ".csv", ".log", ".json", ".xml"}:
        testo = normalizza_testo(decodifica_testo(dati))
    elif estensione in {".html", ".htm"}:
        estrattore = EstrattoreHTML()
        estrattore.feed(decodifica_testo(dati))
        testo = estrattore.testo()
    elif estensione == ".pdf":
        try:
            from pypdf import PdfReader
        except ImportError as errore:
            raise ValueError("Parser PDF non installato") from errore
        lettore = PdfReader(io.BytesIO(dati), strict=False)
        testo = normalizza_testo("\n\n".join((pagina.extract_text() or "") for pagina in lettore.pages))
    elif estensione in {".docx", ".odt"}:
        testo = testo_da_xml_documento(dati, estensione)
    elif estensione == ".epub":
        testo = testo_da_epub(dati)
    else:
        testo = testo_con_textutil(dati, estensione)

    if not testo:
        raise ValueError("Il documento non contiene testo estraibile; un PDF scansionato richiede OCR")
    return {
        "nome": Path(nome_sicuro).stem or "Documento importato",
        "testo": testo,
        "formato": estensione.removeprefix("."),
        "caratteri": len(testo),
    }


def trova_eseguibile(nome):
    candidati = [
        shutil.which(nome),
        f"/opt/homebrew/bin/{nome}",
        f"/usr/local/bin/{nome}",
        f"/usr/bin/{nome}",
    ]
    versioni_pyenv = Path.home() / ".pyenv" / "versions"
    if versioni_pyenv.exists():
        candidati.extend(str(percorso) for percorso in sorted(versioni_pyenv.glob(f"*/bin/{nome}"), reverse=True))
    return next((percorso for percorso in candidati if percorso and Path(percorso).is_file()), None)


async def trascrivi_audio(dati, estensione, lingua):
    whisper = trova_eseguibile("whisper")
    ffmpeg = trova_eseguibile("ffmpeg")
    if not whisper or not ffmpeg:
        raise RuntimeError("Whisper o ffmpeg non sono installati sul Mac")
    estensione = estensione.lower().removeprefix(".")
    if estensione not in {"webm", "wav", "mp3", "m4a", "mp4", "ogg", "aac", "flac"}:
        estensione = "webm"

    directory_modello = CACHE_DIR / "whisper"
    directory_modello.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="memonote-trascrizione-") as directory:
        percorso_audio = Path(directory) / f"registrazione.{estensione}"
        percorso_audio.write_bytes(dati)
        comando = [
            whisper, str(percorso_audio),
            "--model", WHISPER_MODEL,
            "--model_dir", str(directory_modello),
            "--device", "cpu",
            "--output_dir", directory,
            "--output_format", "json",
            "--verbose", "False",
            "--fp16", "False",
        ]
        if lingua in VOCI:
            comando.extend(["--language", lingua])
        ambiente = os.environ.copy()
        cartelle_bin = {str(Path(whisper).parent), str(Path(ffmpeg).parent)}
        ambiente["PATH"] = os.pathsep.join((*cartelle_bin, ambiente.get("PATH", "")))
        processo = await asyncio.create_subprocess_exec(
            *comando,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=ambiente,
        )
        try:
            stdout, stderr = await asyncio.wait_for(processo.communicate(), timeout=900)
        except asyncio.TimeoutError as errore:
            processo.kill()
            await processo.wait()
            raise RuntimeError("La trascrizione ha superato il tempo massimo") from errore
        if processo.returncode:
            dettaglio = (stderr or stdout).decode(errors="replace").strip()[-1000:]
            raise RuntimeError(dettaglio or "Whisper non ha completato la trascrizione")
        percorso_json = Path(directory) / "registrazione.json"
        if not percorso_json.exists():
            raise RuntimeError("Whisper non ha prodotto il risultato atteso")
        risultato = json.loads(percorso_json.read_text(encoding="utf-8"))
        testo = normalizza_testo(risultato.get("text", ""))
        if not testo:
            raise RuntimeError("Nessuna voce riconoscibile nella registrazione")
        LOGGER.info("trascrizione_completata")
        return {
            "testo": testo,
            "lingua": risultato.get("language", lingua),
            "segmenti": len(risultato.get("segments", [])),
            "modello": WHISPER_MODEL,
        }

PAGE = r"""<!doctype html>
<html><head><meta charset="utf-8"><title>MemoNote</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
:root{
  --bg: #f0f0f0;
  --panel: #e8e8e8;
  --panel-hi: #f5f5f5;
  --panel-lo: #d8d8d8;
  --ink: #1a1a1a;
  --muted: #777;
  --accent: #2b7de9;
  --accent-dim: #1a5bb5;
  --ok: #34c759;
  --err: #ff3b30;
  --track: #ccc;
  --border: rgba(0,0,0,0.12);
  --schermo-bg: #fff;
  --schermo-testo: #1a1a1a;
  --schermo-placeholder: #aaa;
  --toolbar-bg: #e0e0e0;
  --binder-w: 220px;
  --footer-h: 28px;
}
:root[data-tema="scuro"]{
  --bg: #1e1e1e;
  --panel: #252525;
  --panel-hi: #2e2e2e;
  --panel-lo: #1a1a1a;
  --ink: #e0e0e0;
  --muted: #888;
  --accent: #4da3ff;
  --accent-dim: #2b7de9;
  --ok: #30d158;
  --err: #ff453a;
  --track: #444;
  --border: rgba(255,255,255,0.08);
  --schermo-bg: #2a2a2a;
  --schermo-testo: #e0e0e0;
  --schermo-placeholder: #666;
  --toolbar-bg: #2a2a2a;
}
*{box-sizing:border-box;margin:0;padding:0}
html,body{height:100%;overflow:hidden}
body{
  display:flex;flex-direction:column;
  background:var(--bg);color:var(--ink);
  font:13px -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;
  transition:background .15s,color .15s;
}

/* === TOOLBAR === */
.toolbar{
  display:flex;align-items:center;gap:2px;padding:4px 8px;
  background:var(--toolbar-bg);border-bottom:1px solid var(--border);
  flex:0 0 auto;min-height:36px;
}
.toolbar-gruppo{display:flex;align-items:center;gap:2px}
.toolbar-sep{width:1px;height:20px;background:var(--border);margin:0 4px}
.tb{
  padding:4px 8px;border-radius:4px;border:none;cursor:pointer;
  background:transparent;color:var(--ink);font-size:13px;
  display:flex;align-items:center;gap:4px;white-space:nowrap;
  transition:background .1s;
}
.tb:hover{background:var(--panel-lo)}
.tb.attiva{background:var(--accent);color:#fff}
.tb:disabled{opacity:.35;cursor:not-allowed}
.tb-icon{font-size:14px}
.toolbar-spacer{flex:1}
.toolbar-titolo{font-size:13px;font-weight:600;color:var(--ink);padding:0 8px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;max-width:300px}
.toolbar-volume{
  display:flex;align-items:center;gap:5px;padding:0 6px;min-width:150px;
  color:var(--muted);font-size:11px;
}
.toolbar-volume input[type=range]{width:82px;accent-color:var(--accent);cursor:pointer}
.toolbar-volume output{min-width:30px;font:10px ui-monospace,monospace;text-align:right}

/* === LAYOUT === */
.layout{display:flex;flex:1;overflow:hidden}

/* === BINDER === */
.binder{
  flex:0 0 var(--binder-w);display:flex;flex-direction:column;
  background:var(--panel);border-right:1px solid var(--border);
  overflow:hidden;transition:width .15s,opacity .15s;
}
.binder.chiusa{width:0!important;opacity:0;pointer-events:none;border:none}
.binder-header{
  display:flex;align-items:center;justify-content:space-between;
  padding:6px 10px;border-bottom:1px solid var(--border);flex:0 0 auto;
}
.binder-header h3{margin:0;font-size:11px;font-weight:600;text-transform:uppercase;letter-spacing:.5px;color:var(--muted)}
.binder-azioni{display:flex;gap:2px}
.binder-azioni button{
  width:auto;padding:2px 6px;font-size:11px;border-radius:3px;
  background:transparent;color:var(--muted);border:none;cursor:pointer;
}
.binder-azioni button:hover{background:var(--panel-lo);color:var(--ink)}
.binder-albero{flex:1;overflow-y:auto;overflow-x:hidden;padding:2px 0;scrollbar-width:thin}
.nodo{
  display:flex;align-items:center;gap:3px;padding:3px 8px;cursor:pointer;
  font-size:12px;user-select:none;white-space:nowrap;
  transition:background .08s;
}
.nodo:hover{background:var(--panel-hi)}
.nodo.attivo{background:var(--accent);color:#fff}
.nodo .freccia{flex:0 0 14px;width:14px;text-align:center;font-size:8px;color:var(--muted);transition:transform .12s}
.nodo.attivo .freccia{color:rgba(255,255,255,.7)}
.nodo .freccia.ruota{transform:rotate(90deg)}
.nodo .icona{flex:0 0 16px;font-size:12px;text-align:center}
.nodo.attivo .icona{filter:brightness(10)}
.nodo .nome{flex:1;overflow:hidden;text-overflow:ellipsis}
.figli{padding-left:12px}
.figli.nascosta{display:none}

/* === EDITOR CENTER === */
.editor-center{flex:1;display:flex;flex-direction:column;overflow:hidden;background:var(--bg)}

/* Editor riga superiore (play + ricerca) */
.editor-top{
  display:flex;align-items:center;gap:8px;padding:6px 12px;
  border-bottom:1px solid var(--border);flex:0 0 auto;background:var(--panel);
}
.editor-top .play-btn{
  padding:4px 14px;border-radius:4px;border:none;cursor:pointer;
  background:var(--ok);color:#fff;font-size:12px;font-weight:600;
  transition:opacity .1s;
}
.editor-top .play-btn:hover{opacity:.85}
.editor-top .play-btn:disabled{opacity:.35;cursor:not-allowed}
.barra{flex:1;height:4px;border-radius:2px;background:var(--track);overflow:hidden}
.barra-riempi{height:100%;width:0%;background:var(--accent);transition:width .15s linear}
.editor-top .stato{font:11px ui-monospace,monospace;color:var(--muted)}
.editor-top .led{display:inline-block;width:7px;height:7px;border-radius:50%;background:var(--track);margin-right:4px;vertical-align:middle}
.editor-top .led.on,.editor-top .led.pronto{background:var(--ok)}
.editor-top .led.wait,.editor-top .led.attesa{background:var(--accent);animation:pulse 1s infinite}
.editor-top .led.err,.editor-top .led.errore{background:var(--err)}
.editor-top .ricerca-wrap{display:flex;align-items:center;gap:4px}
.editor-top input[type=text]{
  padding:3px 8px;border-radius:3px;border:1px solid var(--border);
  background:var(--schermo-bg);color:var(--ink);font-size:12px;width:160px;outline:none;
}
.editor-top input[type=text]:focus{border-color:var(--accent)}
.editor-top .parole{font:11px ui-monospace,monospace;color:var(--muted);white-space:nowrap}
.mic-btn{
  width:26px;height:26px;padding:0;border-radius:50%;border:1px solid var(--border);
  background:var(--panel-hi);color:var(--ink);font-size:13px;cursor:pointer;
  display:flex;align-items:center;justify-content:center;
}
.mic-btn.live,.mic-btn.attivo{background:var(--err);color:#fff;animation:pulse 1s infinite}
.mic-btn:disabled{opacity:.3;cursor:not-allowed}

/* Editor scrittura */
.editor-write{flex:1;display:flex;justify-content:center;overflow:hidden;padding:0}
textarea.editor-ta{
  width:100%;height:100%;resize:none;border:none;outline:none;
  padding:24px 32px;
  font:17px/1.8 Georgia,"Palatino Linotype",serif;
  background:var(--schermo-bg);color:var(--schermo-testo);
  transition:background .15s,color .15s;
}
textarea.editor-ta::placeholder{color:var(--schermo-placeholder)}

/* Footer bar */
.footer-bar{
  display:flex;align-items:center;justify-content:flex-end;gap:12px;
  padding:2px 12px;height:var(--footer-h);
  background:var(--panel);border-top:1px solid var(--border);
  font:11px ui-monospace,monospace;color:var(--muted);flex:0 0 auto;
}
.footer-bar .counter{}

/* === INSPECTOR === */
.inspector{
  flex:0 0 200px;display:flex;flex-direction:column;
  background:var(--panel);border-left:1px solid var(--border);
  overflow:hidden;transition:width .15s,opacity .15s;
}
.inspector.chiusa{width:0!important;opacity:0;pointer-events:none;border:none}
.inspector-header{
  padding:6px 10px;border-bottom:1px solid var(--border);flex:0 0 auto;
}
.inspector-header h3{margin:0;font-size:11px;font-weight:600;text-transform:uppercase;letter-spacing:.5px;color:var(--muted)}
.inspector-body{flex:1;overflow-y:auto;padding:0}
.inspector-sez{padding:8px 10px;border-bottom:1px solid var(--border)}
.inspector-lbl{font-size:10px;font-weight:600;color:var(--muted);text-transform:uppercase;letter-spacing:.3px;margin-bottom:3px}
.inspector-val{font-size:12px;color:var(--ink)}
.inspector-input,.inspector-select{
  width:100%;padding:4px 6px;border-radius:3px;border:1px solid var(--border);
  background:var(--schermo-bg);color:var(--ink);font-size:12px;outline:none;
}
.inspector-input:focus,.inspector-select:focus{border-color:var(--accent)}

/* === REGOLAZIONI VOCE (popup) === */
.reg-popup{
  display:none;flex-direction:column;gap:10px;
  position:fixed;top:44px;right:12px;z-index:60;
  width:210px;max-height:calc(100vh - 60px);overflow-y:auto;
  background:var(--panel);border-radius:6px;padding:12px;
  box-shadow:0 8px 24px rgba(0,0,0,.25);border:1px solid var(--border);
}
.reg-popup.aperta{display:flex}
.reg-sez{display:flex;flex-direction:column;gap:4px}
.reg-lbl{font-size:10px;font-weight:600;color:var(--muted);text-transform:uppercase}
.reg-sel{padding:4px 6px;border-radius:3px;border:1px solid var(--border);background:var(--schermo-bg);color:var(--ink);font-size:12px;outline:none}
.reg-ctrl{display:flex;flex-direction:column;gap:3px}
.reg-ctrl .lbl{font-size:10px;color:var(--muted);display:flex;justify-content:space-between}
.reg-ctrl input[type=range]{
  -webkit-appearance:none;width:100%;height:3px;border-radius:2px;background:var(--track);outline:none;margin:0;
}
.reg-ctrl input[type=range]::-webkit-slider-thumb{
  -webkit-appearance:none;width:12px;height:12px;border-radius:50%;background:var(--accent);cursor:pointer;border:none;
}
.gen-toggle{display:flex;align-items:center;gap:4px;font-size:10px;color:var(--muted)}
.gen-sw{
  width:30px;height:16px;border-radius:8px;background:var(--track);
  border:none;padding:0;cursor:pointer;position:relative;
}
.gen-sw .knob{
  position:absolute;top:2px;left:2px;width:12px;height:12px;border-radius:50%;
  background:#fff;transition:transform .15s;
}
.gen-sw.on .knob{transform:translateX(14px)}
.btn-sm{width:100%;padding:4px;border-radius:3px;border:1px solid var(--border);background:var(--panel-hi);color:var(--ink);font-size:11px;cursor:pointer}
.btn-sm:hover{background:var(--panel-lo)}

/* === IMPORTAZIONE E REGISTRAZIONE === */
.modal-overlay{
  position:fixed;inset:0;z-index:100;display:flex;align-items:center;justify-content:center;
  padding:24px;background:rgba(0,0,0,.58);backdrop-filter:blur(3px);
}
.modal-overlay[hidden]{display:none}
.modal-card{
  width:min(460px,100%);padding:22px;border:1px solid var(--border);border-radius:10px;
  background:var(--panel);box-shadow:0 24px 70px rgba(0,0,0,.4);
}
.modal-card h2{font-size:18px;margin-bottom:7px}
.modal-card p{color:var(--muted);font-size:12px;line-height:1.5;margin-bottom:15px}
.modal-riga{display:flex;gap:8px;align-items:center;margin-top:12px}
.modal-riga .reg-sel{flex:1}
.modal-btn{
  padding:8px 13px;border-radius:5px;border:1px solid var(--border);cursor:pointer;
  background:var(--panel-hi);color:var(--ink);font-size:12px;font-weight:600;
}
.modal-btn:hover{background:var(--panel-lo)}
.modal-btn.primario{background:var(--accent);color:#fff;border-color:transparent}
.modal-btn.stop{background:var(--err);color:#fff;border-color:transparent}
.modal-btn:disabled{opacity:.38;cursor:not-allowed}
.rec-stato{
  min-height:68px;display:flex;align-items:center;justify-content:center;gap:10px;
  margin:14px 0;border:1px solid var(--border);border-radius:7px;background:var(--schermo-bg);
  font:13px ui-monospace,monospace;color:var(--muted);
}
.rec-punto{width:10px;height:10px;border-radius:50%;background:var(--track)}
.rec-punto.live{background:var(--err);animation:pulse 1s infinite}
.rec-punto.wait{background:var(--accent);animation:pulse 1s infinite}
.formati-help{font-size:10px!important;margin:8px 0 0!important}

/* === MODALITÀ MEMOREPETITION === */
[hidden]{display:none!important}
.mode-switch{
  display:flex;align-items:center;gap:2px;padding:2px;border-radius:6px;
  background:var(--panel-lo);border:1px solid var(--border);
}
.mode-switch button{
  border:0;border-radius:4px;padding:4px 9px;background:transparent;
  color:var(--muted);font-size:11px;font-weight:700;cursor:pointer;
}
.mode-switch button.attiva{background:var(--accent);color:#fff}
.memo-shell{
  flex:1;min-height:0;overflow:auto;padding:22px;
  background:linear-gradient(145deg,var(--bg),var(--panel));
}
.memo-contenuto{width:min(1180px,100%);margin:0 auto}
.memo-intestazione{display:flex;align-items:flex-end;justify-content:space-between;gap:20px;margin-bottom:18px}
.memo-eyebrow{font-size:10px;font-weight:800;letter-spacing:.12em;text-transform:uppercase;color:var(--accent)}
.memo-intestazione h1{font:700 27px/1.2 Georgia,serif;margin-top:5px}
.memo-sottotitolo{color:var(--muted);margin-top:5px}
.memo-grid{display:grid;grid-template-columns:minmax(0,1fr) 290px;gap:16px;align-items:start}
.memo-card{background:var(--panel-hi);border:1px solid var(--border);border-radius:12px;box-shadow:0 10px 28px rgba(0,0,0,.08)}
.memo-mode-picker{margin-bottom:16px;padding:16px}
.memo-mode-picker h2{font-size:15px;margin-bottom:4px}
.memo-mode-picker p{font-size:11px;color:var(--muted);margin-bottom:12px}
.memo-mode-options{display:grid;grid-template-columns:repeat(6,minmax(0,1fr));gap:7px}
.memo-mode-option{
  min-height:58px;padding:8px 5px;border:1px solid var(--border);border-radius:8px;
  background:var(--panel);color:var(--ink);cursor:pointer;font-size:11px;font-weight:700;
}
.memo-mode-option span{display:block;font-size:19px;margin-bottom:3px}
.memo-mode-option.attiva{border-color:var(--accent);background:color-mix(in srgb,var(--accent) 14%,var(--panel));color:var(--accent)}
.memo-player{padding:22px;min-height:500px;display:flex;flex-direction:column}
.memo-player-top{display:flex;align-items:center;justify-content:space-between;gap:12px}
.memo-badge{padding:5px 9px;border-radius:999px;background:color-mix(in srgb,var(--accent) 16%,transparent);color:var(--accent);font-size:10px;font-weight:800;text-transform:uppercase}
.memo-stato{font:11px ui-monospace,monospace;color:var(--muted)}
.memo-stato.live{color:var(--ok)}
.memo-edit-bar{
  display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;
  margin-top:14px;padding:10px 12px;border:1px solid var(--border);border-radius:8px;
  background:var(--panel);
}
.memo-edit-copy{display:flex;flex-direction:column;gap:2px}
.memo-edit-copy strong{font-size:12px}
.memo-edit-copy span{font-size:10px;color:var(--muted)}
.memo-edit-actions{display:flex;align-items:center;gap:6px;flex-wrap:wrap}
.memo-edit-actions .memo-btn{padding:6px 9px}
.memo-unita-nav{display:flex;gap:6px;flex-wrap:wrap;margin:20px 0 14px;min-width:0;max-width:100%}
.memo-unita-nav button{
  width:28px;height:28px;border-radius:50%;border:1px solid var(--border);
  background:var(--panel);color:var(--muted);font-size:11px;cursor:pointer;
}
.memo-unita-nav button.attiva{background:var(--accent);border-color:var(--accent);color:#fff}
.memo-unita-nav button.completata{box-shadow:inset 0 -3px var(--ok)}
.memo-testo{
  flex:1;min-height:230px;max-height:420px;overflow:auto;padding:26px;
  border:1px solid var(--border);border-radius:10px;background:var(--schermo-bg);
  color:var(--schermo-testo);font:22px/1.75 Georgia,serif;white-space:pre-wrap;
}
.memo-testo mark{background:color-mix(in srgb,var(--accent) 38%,transparent);color:inherit;border-radius:3px;padding:1px 0}
.memo-player.solo-audio .memo-testo{display:none}
.memo-step-instruction{
  margin:12px 0;padding:10px 12px;border-left:3px solid var(--accent);
  border-radius:5px;background:color-mix(in srgb,var(--accent) 8%,var(--panel));
  color:var(--ink);font-size:12px;line-height:1.45;
}
.memo-continua{align-self:center;margin-top:12px;padding:9px 16px!important}
.memo-testo-editor{
  width:100%;flex:1;min-height:230px;max-height:420px;resize:vertical;overflow:auto;padding:26px;
  border:2px solid var(--accent);border-radius:10px;outline:none;background:var(--schermo-bg);
  color:var(--schermo-testo);font:22px/1.75 Georgia,serif;
  box-shadow:0 0 0 3px color-mix(in srgb,var(--accent) 14%,transparent);
}
.memo-testo-editor::selection{background:color-mix(in srgb,var(--accent) 45%,transparent)}
.memo-meta{display:flex;justify-content:space-between;gap:12px;margin:13px 0;color:var(--muted);font-size:11px}
.memo-trasporto{display:flex;justify-content:center;align-items:center;gap:10px;margin-top:4px}
.memo-trasporto button{
  width:42px;height:42px;border:1px solid var(--border);border-radius:50%;
  background:var(--panel);color:var(--ink);font-size:18px;cursor:pointer;
}
.memo-trasporto .memo-play{width:58px;height:58px;background:var(--accent);border-color:var(--accent);color:#fff;font-size:22px}
.memo-review{display:flex;align-items:center;justify-content:center;gap:8px;margin-top:16px}
.memo-review span{font-size:11px;color:var(--muted);margin-right:3px}
.memo-review button,.memo-btn{
  border:1px solid var(--border);border-radius:6px;padding:7px 10px;
  background:var(--panel);color:var(--ink);font-size:11px;font-weight:700;cursor:pointer;
}
.memo-btn.primario{background:var(--accent);color:#fff;border-color:var(--accent)}
.memo-btn.pericolo{color:var(--err)}
.memo-laterale{padding:16px;display:flex;flex-direction:column;gap:15px}
.memo-laterale h2{font-size:14px}
.memo-campo{display:flex;flex-direction:column;gap:5px}
.memo-campo label{font-size:10px;font-weight:700;color:var(--muted);text-transform:uppercase}
.memo-campo select,.memo-campo input[type=number],.memo-campo input[type=text]{
  width:100%;padding:7px;border:1px solid var(--border);border-radius:5px;
  background:var(--schermo-bg);color:var(--ink);font-size:12px;
}
.memo-campo input[type=range]{width:100%;accent-color:var(--accent)}
.memo-campo input[type=checkbox]{accent-color:var(--accent)}
.memo-check{display:flex;align-items:center;gap:7px;color:var(--ink);font-size:11px!important;text-transform:none!important;cursor:pointer}
.memo-mode-settings{display:flex;flex-direction:column;gap:10px;padding:11px;border:1px solid var(--border);border-radius:8px;background:var(--panel)}
.memo-mode-settings h3{font-size:11px;color:var(--accent);text-transform:uppercase;letter-spacing:.04em}
.memo-mode-help{font-size:10px;line-height:1.45;color:var(--muted)}
.memo-debug{margin-top:15px;padding:10px;border:1px dashed var(--border);border-radius:7px;background:var(--panel)}
.memo-debug summary{cursor:pointer;font-size:11px;font-weight:700;color:var(--accent)}
.memo-debug pre{max-height:260px;overflow:auto;margin-top:8px;white-space:pre-wrap;font:10px/1.55 ui-monospace,monospace;color:var(--muted)}
.memo-inline{display:flex;align-items:center;justify-content:space-between;gap:8px}
.memo-inline output{font:11px ui-monospace,monospace;color:var(--muted)}
.memo-azioni{display:grid;grid-template-columns:1fr 1fr;gap:7px}
.memo-registrazione{padding-top:13px;border-top:1px solid var(--border)}
.memo-rec-stato{min-height:18px;color:var(--muted);font-size:10px;line-height:1.4;margin-top:6px}
.memo-porzione{display:flex;align-items:center;gap:7px;flex-wrap:wrap;margin:12px 0 4px;font-size:11px;color:var(--muted)}
.memo-porzione input{width:64px;padding:5px 7px;border:1px solid var(--border);border-radius:6px;background:var(--panel);color:inherit;font:inherit;text-align:center}
.memo-porzione #memo-porzione-nota{margin-left:auto;font-weight:700;color:var(--accent)}
.memo-vuoto{display:grid;place-items:center;min-height:430px;text-align:center;color:var(--muted)}
.memo-vuoto strong{display:block;color:var(--ink);font:700 22px Georgia,serif;margin-bottom:8px}
@media(max-width:1000px){.memo-mode-options{grid-template-columns:repeat(3,1fr)}}
@media(max-width:850px){.memo-grid{grid-template-columns:minmax(0,1fr)}.memo-shell{padding:12px}.memo-intestazione{align-items:flex-start;flex-direction:column}.memo-testo{font-size:18px}}

/* === TOUCH E SCHERMI STRETTI ===
   Su un telefono il dito ha bisogno di ~44px e lo schermo non ha una colonna
   da regalare al Binder: diventa un pannello che scorre sopra il contenuto. */
@media(pointer:coarse){
  .tb,.memo-trasporto button,.memo-btn,.memo-review button{min-height:44px}
  .memo-unita-nav button{width:40px;height:40px;font-size:13px}
  .memo-porzione input{min-height:44px;font-size:16px}
  .memo-campo select,.memo-campo input{min-height:44px;font-size:16px}
}
@media(max-width:760px){
  .toolbar{overflow-x:auto;overflow-y:hidden;scrollbar-width:none;padding-bottom:env(safe-area-inset-bottom,0)}
  .toolbar::-webkit-scrollbar{display:none}
  .toolbar-titolo{display:none}
  .toolbar-spacer{flex:0 0 4px}
  .toolbar-volume{min-width:auto;padding:0 4px}
  .toolbar-volume input[type=range]{width:56px}
  .tb{font-size:0;gap:0;padding:6px 9px}
  .tb .tb-icon{font-size:17px}
  .mode-switch button{font-size:12px;padding:6px 10px}
  .layout{position:relative}
  .binder{
    position:absolute;inset:0 auto 0 0;z-index:20;width:min(280px,82vw);
    flex:0 0 auto;box-shadow:0 0 0 100vmax rgba(0,0,0,.45);
  }
  .binder.chiusa{box-shadow:none}
  .memo-mode-options{grid-template-columns:repeat(2,1fr);gap:6px}
  .memo-mode-option{padding:10px 6px;font-size:12px}
  .memo-mode-option span{font-size:19px}
  .memo-shell{padding:10px 10px calc(14px + env(safe-area-inset-bottom,0))}
  .memo-intestazione h1{font:700 21px/1.2 Georgia,serif}
  /* Con centinaia di unità il ritorno a capo diventa un muro: una riga che scorre. */
  .memo-unita-nav{flex-wrap:nowrap;overflow-x:auto;scroll-snap-type:x proximity;padding-bottom:4px;margin:14px 0 10px}
  .memo-unita-nav button{flex:0 0 auto;scroll-snap-align:center}
  .memo-porzione{gap:6px}
  .memo-porzione #memo-porzione-nota{margin-left:0;flex:1 0 100%}
  .memo-testo{font-size:17px}
  .memo-azioni{grid-template-columns:1fr}
}
@media(max-width:400px){
  .memo-mode-options{grid-template-columns:1fr 1fr}
  .memo-porzione label{font-size:10px}
}

@keyframes pulse{0%,100%{opacity:1}50%{opacity:.35}}
@media(prefers-reduced-motion:reduce){.led.wait{animation:none;opacity:1}button{transition:none}}
</style>
</head><body>

<!-- TOOLBAR -->
<div class="toolbar">
  <div class="mode-switch" role="tablist" aria-label="Modalità applicazione">
    <button id="tb-scrivi" class="attiva" role="tab" aria-selected="true">Scrivi</button>
    <button id="tb-memo" role="tab" aria-selected="false">MemoRepetition</button>
  </div>
  <div class="toolbar-sep"></div>
  <div class="toolbar-gruppo">
    <button class="tb" id="tb-binder" title="Mostra/Nascondi Binder"><span class="tb-icon">&#9776;</span></button>
  </div>
  <div class="toolbar-sep"></div>
  <div class="toolbar-gruppo">
    <button class="tb" id="tb-nuovo-doc" title="Nuovo Documento"><span class="tb-icon">+</span> Doc</button>
    <button class="tb" id="tb-nuova-cart" title="Nuova Cartella"><span class="tb-icon">&#128193;</span> Cart</button>
    <button class="tb" id="tb-importa" title="Importa documenti"><span class="tb-icon">&#8679;</span> Importa</button>
    <input id="file-importa" type="file" hidden multiple accept=".pdf,.txt,.md,.markdown,.docx,.doc,.rtf,.odt,.epub,.html,.htm,.csv,.json,.xml,.log">
  </div>
  <div class="toolbar-sep"></div>
  <div class="toolbar-gruppo">
    <button class="tb" id="tb-voce" title="Apri impostazioni voce" aria-haspopup="true" aria-expanded="false"><span class="tb-icon">&#9881;</span> Voce</button>
    <button class="tb" id="tb-registra" title="Registra e trascrivi"><span class="tb-icon">&#9210;</span> Registra</button>
  </div>
  <div class="toolbar-sep"></div>
  <label class="toolbar-volume" for="volume" title="Volume generale, separato dalle impostazioni della voce">
    <span aria-hidden="true">&#128266;</span>
    <input type="range" id="volume" min="0" max="150" step="5" value="100" aria-label="Volume generale">
    <output id="volume_out" for="volume">100%</output>
  </label>
  <div class="toolbar-spacer"></div>
  <span class="toolbar-titolo" id="toolbar-titolo">MemoNote</span>
  <div class="toolbar-spacer"></div>
  <div class="toolbar-gruppo">
    <button class="tb" id="tb-inspector" title="Mostra/Nascondi Inspector"><span class="tb-icon">i</span></button>
    <button class="tb" id="tb-tema" title="Tema chiaro/scuro"><span class="tb-icon">&#9790;</span></button>
  </div>
</div>

<!-- IMPOSTAZIONI VOCE: accessibili sia da Scrivi sia da MemoRepetition -->
<div class="reg-popup" id="regolazioni">
  <div class="reg-sez">
    <label class="reg-lbl">Lingua</label>
    <select class="reg-sel" id="lingua">
      <option value="it">Italiano</option>
      <option value="fr">Francese</option>
      <option value="es">Spagnolo</option>
      <option value="en">Inglese</option>
      <option value="de">Tedesco</option>
      <option value="pt">Portoghese</option>
      <option value="el">Greco</option>
      <option value="ru">Russo</option>
      <option value="ar">Arabo</option>
    </select>
  </div>
  <div class="reg-sez">
    <label class="reg-lbl" for="voce">Voce neurale</label>
    <select class="reg-sel" id="voce" aria-label="Voce neurale"></select>
  </div>
  <div class="reg-sez">
    <div class="gen-toggle">
      <span>M</span>
      <button class="gen-sw" id="filtro-genere"><div class="knob"></div></button>
      <span>F</span>
    </div>
    <select class="reg-sel" id="preset"></select>
    <button class="btn-sm" id="salva-preset">Salva voce</button>
  </div>
  <div class="reg-ctrl">
    <label class="lbl">Velocità <span id="rate_out">-10</span>%</label>
    <input type="range" id="rate" min="-50" max="100" step="5" value="-10">
  </div>
  <div class="reg-ctrl">
    <label class="lbl">Tonalità <span id="pitch_out">0</span></label>
    <input type="range" id="pitch" min="-50" max="50" step="5" value="0">
  </div>
  <div class="reg-ctrl">
    <label class="lbl">M/F <span id="genere_out">50</span></label>
    <input type="range" id="genere" min="0" max="100" step="5" value="50">
  </div>
</div>

<!-- LAYOUT -->
<div class="layout">

  <!-- BINDER -->
  <div class="binder" id="binder-colonna">
    <div class="binder-header">
      <h3>Binder</h3>
    </div>
    <div class="binder-albero" id="binder-albero"></div>
  </div>

  <!-- EDITOR -->
  <div class="editor-center" style="position:relative">
    <div class="editor-top">
      <button class="play-btn" id="play" disabled>&#9654; Start</button>
      <div class="barra"><div class="barra-riempi" id="barra-progresso-riempi"></div></div>
      <span class="stato"><span class="led" id="led"></span><span id="stato_testo">seleziona un documento</span></span>
      <div class="ricerca-wrap">
        <input type="text" id="ricerca" placeholder="Cerca...">
        <button class="tb" id="ricerca-avanti" style="padding:2px 6px" title="Avanti">&#9660;</button>
      </div>
      <span class="parole" id="conteggio">0 parole</span>
      <button class="mic-btn" id="microfono" title="Dettatura">&#127908;</button>
    </div>
    <div class="editor-write" style="position:relative">
      <div class="specchio" id="specchio" aria-hidden="true" style="position:absolute;inset:0;padding:24px 32px;overflow:auto;font:17px/1.8 Georgia,'Palatino Linotype',serif;white-space:pre-wrap;word-wrap:break-word;color:transparent;pointer-events:none;z-index:0"></div>
      <textarea class="editor-ta" id="testo" placeholder="Seleziona un documento nel binder o creane uno nuovo..." spellcheck="false" style="z-index:1;position:relative"></textarea>
    </div>
    <div class="footer-bar">
      <span class="counter" id="footer-parole">0 parole</span>
    </div>

  </div>

  <!-- INSPECTOR -->
  <div class="inspector" id="inspector-colonna">
    <div class="inspector-header"><h3>Inspector</h3></div>
    <div class="inspector-body" id="inspector-body">
      <div class="inspector-sez"><div class="inspector-lbl">Nessun documento</div></div>
    </div>
  </div>

</div>

<!-- MEMOREPETITION: usa sempre il documento aperto nel Binder -->
<main class="memo-shell" id="memo-shell" hidden>
  <div class="memo-contenuto">
    <header class="memo-intestazione">
      <div>
        <div class="memo-eyebrow">MemoNote · MemoRepetition</div>
        <h1 id="memo-titolo">Nessun documento selezionato</h1>
        <p class="memo-sottotitolo" id="memo-sottotitolo">Scrivi una nota e trasformala in una sessione di memoria.</p>
      </div>
      <div class="memo-azioni">
        <button class="memo-btn primario" id="memo-sincronizza">Sincronizza testo</button>
      </div>
    </header>
    <div id="memo-vuoto" class="memo-card memo-vuoto">
      <div><strong>Apri prima un documento</strong>Torna a Scrivi, seleziona una nota nel Binder e riapri MemoRepetition.</div>
    </div>
    <section class="memo-card memo-mode-picker" id="memo-mode-picker" hidden aria-labelledby="memo-mode-title">
      <h2 id="memo-mode-title">Che cosa vuoi imparare?</h2>
      <p>Il tipo scelto cambia suddivisione, sequenza, richiami e parametri della sessione.</p>
      <div class="memo-mode-options" role="radiogroup" aria-label="Tipo di contenuto">
        <button class="memo-mode-option" data-learning-mode="poetry"><span>📝</span>Poesia</button>
        <button class="memo-mode-option" data-learning-mode="quran"><span>☪️</span>Corano</button>
        <button class="memo-mode-option" data-learning-mode="text"><span>📖</span>Testo / Discorso</button>
        <button class="memo-mode-option" data-learning-mode="scientific"><span>🔬</span>Scientifico</button>
        <button class="memo-mode-option" data-learning-mode="mathematics"><span>➗</span>Matematica</button>
        <button class="memo-mode-option" data-learning-mode="language"><span>🌍</span>Lingua</button>
        <button class="memo-mode-option" data-learning-mode="custom"><span>⚙️</span>Personalizzato</button>
      </div>
    </section>
    <div class="memo-grid" id="memo-grid" hidden>
      <section class="memo-card memo-player">
        <div class="memo-player-top">
          <span class="memo-badge" id="memo-modo-label">Cumulativa</span>
          <span class="memo-stato" id="memo-stato">Pronto</span>
        </div>
        <div class="memo-edit-bar">
          <div class="memo-edit-copy">
            <strong>Testo e tagli dell'unità</strong>
            <span id="memo-edit-help">Modifica o dividi direttamente il testo mostrato qui sotto.</span>
          </div>
          <div class="memo-edit-actions">
            <button class="memo-btn" id="memo-modifica">&#9998; Modifica</button>
            <div class="memo-edit-actions" id="memo-azioni-taglio" hidden>
              <button class="memo-btn" id="memo-unisci-prima">&#8592; Unisci prima</button>
              <button class="memo-btn" id="memo-dividi">&#9986; Dividi qui</button>
              <button class="memo-btn" id="memo-unisci-dopo">Unisci dopo &#8594;</button>
              <button class="memo-btn primario" id="memo-salva-testo">&#10003; Salva</button>
            </div>
          </div>
        </div>
        <div class="memo-porzione">
          <label for="memo-da">Studia dall'unità</label>
          <input id="memo-da" type="number" min="1" value="1">
          <label for="memo-a">alla</label>
          <input id="memo-a" type="number" min="1" value="1">
          <button class="memo-btn" id="memo-tutto">Tutto il testo</button>
          <span id="memo-porzione-nota"></span>
        </div>
        <div class="memo-unita-nav" id="memo-unita-nav"></div>
        <div class="memo-step-instruction" id="memo-step-instruction" hidden></div>
        <div class="memo-testo" id="memo-testo"></div>
        <textarea class="memo-testo-editor" id="memo-testo-editor" hidden aria-label="Modifica il testo dell'unità"></textarea>
        <button class="memo-btn primario memo-continua" id="memo-continua" hidden>Ho risposto · Continua</button>
        <div class="memo-meta"><span id="memo-progresso">Unità 1</span><span id="memo-sessione">0 ripetizioni</span></div>
        <div class="memo-trasporto">
          <button id="memo-prev" title="Unità precedente">&#8249;</button>
          <button id="memo-restart" title="Ricomincia">&#8634;</button>
          <button class="memo-play" id="memo-play" title="Riproduci o pausa">&#9654;</button>
          <button id="memo-stop" title="Ferma">&#9632;</button>
          <button id="memo-next" title="Unità successiva">&#8250;</button>
        </div>
        <div class="memo-review">
          <span>Com'è andata?</span>
          <button data-memo-review="difficile">Difficile</button>
          <button data-memo-review="medio">Medio</button>
          <button data-memo-review="facile">Facile</button>
        </div>
        <details class="memo-debug" id="memo-debug" hidden>
          <summary>Debug sequenza generata</summary>
          <pre id="memo-debug-sequence"></pre>
        </details>
      </section>
      <aside class="memo-card memo-laterale">
        <h2>Impostazioni sessione</h2>
        <div class="memo-campo"><label for="memo-ascolto">Modalità di ascolto</label>
          <select id="memo-ascolto">
            <option value="normal">Normale</option>
            <option value="loop">Loop continuo</option>
            <option value="sleep">Sonno · stop dopo 10 minuti</option>
          </select>
        </div>
        <div class="memo-campo"><label for="memo-visualizzazione">Durante l'ascolto</label>
          <select id="memo-visualizzazione"><option value="visual">Audio + testo visuale</option><option value="audio">Solo audio</option></select>
        </div>

        <section class="memo-mode-settings" data-mode-settings="poetry" hidden>
          <h3>Poesia · parte, collegamento, cumulativa</h3>
          <div class="memo-campo"><label for="memo-poetry-new">Ripetizioni nuovo verso</label><input id="memo-poetry-new" type="number" min="1" max="99" value="2"></div>
          <div class="memo-campo"><label for="memo-poetry-link">Ripetizioni collegamento</label><input id="memo-poetry-link" type="number" min="1" max="99" value="2"></div>
          <div class="memo-campo"><label for="memo-poetry-cumulative">Ripetizione cumulativa</label><input id="memo-poetry-cumulative" type="number" min="1" max="99" value="1"></div>
          <div class="memo-campo"><label for="memo-poetry-full">Testo completo (inizio/fine)</label><input id="memo-poetry-full" type="number" min="0" max="99" value="1"></div>
        </section>

        <section class="memo-mode-settings" data-mode-settings="quran" hidden>
          <h3>Corano · ayah, rabt, recitazione</h3>
          <div class="memo-campo"><label for="memo-quran-variant">Configurazione</label><select id="memo-quran-variant"><option value="3x3">3×3</option><option value="5x5">5×5</option><option value="10x10">10×10</option><option value="custom">Personalizzata</option></select></div>
          <p class="memo-mode-help">I numeri sono configurazioni, non valori scientificamente “magici”. Per una ayah lunga marca segmenti naturali con <strong>||</strong>.</p>
          <div class="memo-campo"><label for="memo-quran-ayah">Ripetizioni Ayah</label><input id="memo-quran-ayah" data-quran-custom type="number" min="1" max="99" value="3"></div>
          <div class="memo-campo"><label for="memo-quran-link">Ripetizioni collegamento / rabt</label><input id="memo-quran-link" data-quran-custom type="number" min="1" max="99" value="3"></div>
          <div class="memo-campo"><label for="memo-quran-cumulative">Ripetizioni cumulative</label><input id="memo-quran-cumulative" data-quran-custom type="number" min="1" max="99" value="3"></div>
        </section>

        <section class="memo-mode-settings" data-mode-settings="text" hidden>
          <h3>Testo / Discorso · unità semantiche</h3>
          <div class="memo-campo"><label for="memo-text-new">Ripetizioni nuova unità</label><input id="memo-text-new" type="number" min="1" max="99" value="1"></div>
          <div class="memo-campo"><label for="memo-text-link">Ripetizioni collegamento</label><input id="memo-text-link" type="number" min="1" max="99" value="1"></div>
          <div class="memo-campo"><label for="memo-text-cumulative">Ripetizioni cumulative</label><input id="memo-text-cumulative" type="number" min="1" max="99" value="1"></div>
          <div class="memo-campo"><label for="memo-text-full">Testo completo (inizio/fine)</label><input id="memo-text-full" type="number" min="0" max="99" value="1"></div>
        </section>

        <section class="memo-mode-settings" data-mode-settings="scientific" hidden>
          <h3>Scientifico · richiamo e spiegazione</h3>
          <div class="memo-campo"><label for="memo-scientific-pause">Silenzio minimo per risposta (s)</label><input id="memo-scientific-pause" type="number" min="0" max="120" value="8"></div>
          <label class="memo-check"><input id="memo-scientific-relations" type="checkbox" checked> Chiedi relazioni tra concetti</label>
          <label class="memo-check"><input id="memo-scientific-application" type="checkbox" checked> Termina con applicazione</label>
        </section>

        <section class="memo-mode-settings" data-mode-settings="mathematics" hidden>
          <h3>Matematica · esempi svolti e fading</h3>
          <p class="memo-mode-help">Separa con *: esempio svolto, problema guidato, aiuto ridotto, autonomo, misto. MemoNote non inventa esercizi o soluzioni.</p>
          <div class="memo-campo"><label for="memo-math-pause">Tempo minimo per risposta (s)</label><input id="memo-math-pause" type="number" min="0" max="300" value="8"></div>
          <label class="memo-check"><input id="memo-math-predict" type="checkbox" checked> Richiedi previsione prossimo passo</label>
          <label class="memo-check"><input id="memo-math-step" type="checkbox" checked> Mostra soluzione passo passo</label>
          <label class="memo-check"><input id="memo-math-mixed" type="checkbox" checked> Includi problema misto dopo acquisizione</label>
        </section>

        <section class="memo-mode-settings" data-mode-settings="language" hidden>
          <h3>Lingua · input, output e transfer</h3>
          <div class="memo-campo"><label for="memo-language-variant">Contenuto</label><select id="memo-language-variant"><option value="sentence">Frasi / strutture</option><option value="vocabulary">Vocabolario nel contesto</option></select></div>
          <div class="memo-campo"><label for="memo-language-native">Lingua madre</label><input id="memo-language-native" type="text" value="Italiano"></div>
          <div class="memo-campo"><label for="memo-language-target">Lingua da imparare</label><input id="memo-language-target" type="text" placeholder="es. Inglese"></div>
          <div class="memo-campo"><label for="memo-language-audio">Ripetizioni audio</label><input id="memo-language-audio" type="number" min="1" max="99" value="1"></div>
          <div class="memo-campo"><label for="memo-language-pause">Tempo minimo per risposta (s)</label><input id="memo-language-pause" type="number" min="0" max="120" value="5"></div>
          <label class="memo-check"><input id="memo-language-translation" type="checkbox" checked> Mostra traduzione</label>
          <label class="memo-check"><input id="memo-language-recall" type="checkbox" checked> Richiamo senza testo</label>
          <label class="memo-check"><input id="memo-language-production" type="checkbox" checked> Produzione dalla lingua madre</label>
          <label class="memo-check"><input id="memo-language-transfer" type="checkbox" checked> Variazione / transfer</label>
          <p class="memo-mode-help">Formato riga: frase || traduzione || variazione. I contenuti mancanti non vengono generati.</p>
        </section>

        <section class="memo-mode-settings" data-mode-settings="custom" hidden>
          <h3>Personalizzato · sequenza scritta da te</h3>
          <div class="memo-campo"><label for="memo-custom-sequence">Sequenza</label>
            <textarea id="memo-custom-sequence" rows="3" placeholder="FULL A×3 B×3 AB×2 C×3 BC×2 ?ABC"></textarea>
          </div>
          <div class="memo-campo"><label for="memo-custom-pause">Tempo minimo per richiamo (s)</label><input id="memo-custom-pause" type="number" min="0" max="120" value="8"></div>
          <p class="memo-mode-help">A = unità · AB o A+B = insieme · ×N = ripetizioni · FULL = tutta la porzione · ? davanti = richiamo a testo nascosto. Oltre la Z usa sempre A+B.</p>
        </section>

        <div class="memo-campo"><label id="memo-taglio-label" for="memo-taglio">Divisione testo</label>
          <select id="memo-taglio"><option value="auto">Automatica secondo il contenuto</option><option value="personalizzata">Personalizzata con *</option></select>
        </div>
        <div class="memo-campo"><div class="memo-inline"><label for="memo-velocita">Velocità voce</label><output id="memo-velocita-out">1.00×</output></div><input id="memo-velocita" type="range" min="0.65" max="1.25" step="0.05" value="1"></div>
        <div class="memo-campo"><div class="memo-inline"><label for="memo-pausa">Pausa tra azioni</label><output id="memo-pausa-out">3 s</output></div><input id="memo-pausa" type="range" min="0" max="10" step="1" value="3"></div>
        <div class="memo-registrazione">
          <div class="memo-campo"><label for="memo-sorgente">Voce da ascoltare</label><select id="memo-sorgente"><option value="tts">Voce di sintesi</option><option value="personale">La mia registrazione</option></select></div>
          <div class="memo-azioni" style="margin-top:8px">
            <button class="memo-btn" id="memo-registra">&#9679; Registra la mia voce</button>
            <button class="memo-btn pericolo" id="memo-elimina-rec">Elimina</button>
          </div>
          <p class="memo-rec-stato" id="memo-rec-stato">Leggi tutto il testo lasciando una pausa tra le unità.</p>
          <p class="memo-rec-stato" id="memo-archivio">I tuoi dati sono in: …</p>
        </div>
      </aside>
    </div>
  </div>
</main>

<button id="microfono-float" class="mic-btn" style="display:none" title="Dettatura">&#127908;</button>

<div class="modal-overlay" id="trascrizione-modal" hidden role="dialog" aria-modal="true" aria-labelledby="trascrizione-titolo">
  <div class="modal-card">
    <h2 id="trascrizione-titolo">Registra e trascrivi</h2>
    <p>Registra dal microfono oppure scegli un file audio. Whisper trascriverà la voce direttamente nel documento aperto.</p>
    <label class="reg-lbl" for="trascrizione-lingua">Lingua parlata</label>
    <select class="reg-sel" id="trascrizione-lingua">
      <option value="it">Italiano</option><option value="fr">Francese</option>
      <option value="es">Spagnolo</option><option value="en">Inglese</option>
      <option value="de">Tedesco</option><option value="pt">Portoghese</option>
      <option value="el">Greco</option><option value="ru">Russo</option><option value="ar">Arabo</option>
    </select>
    <div class="rec-stato"><span class="rec-punto" id="rec-punto"></span><span id="rec-stato">Pronto per registrare</span></div>
    <div class="modal-riga">
      <button class="modal-btn primario" id="rec-avvia">&#9679; Inizia</button>
      <button class="modal-btn stop" id="rec-ferma" disabled>&#9632; Ferma e trascrivi</button>
      <button class="modal-btn" id="rec-audio-file">Scegli audio</button>
      <input id="file-audio" type="file" hidden accept="audio/*,.webm,.m4a,.mp3,.wav,.ogg,.flac,.mp4,.aac">
    </div>
    <p class="formati-help">Al primo utilizzo il modello locale può richiedere qualche minuto per essere preparato.</p>
    <div class="modal-riga" style="justify-content:flex-end">
      <button class="modal-btn" id="rec-chiudi">Chiudi</button>
    </div>
  </div>
</div>

<script>
const $ = (id) => document.getElementById(id);

/* ===== TEMA ===== */
function applicaTema(t) {
  document.documentElement.dataset.tema = t;
  $("tb-tema").classList.toggle("attiva", t === "scuro");
  localStorage.setItem("tema", t);
}
applicaTema(localStorage.getItem("tema") || "scuro");
$("tb-tema").addEventListener("click", () => {
  applicaTema(document.documentElement.dataset.tema === "scuro" ? "chiaro" : "scuro");
});

/* ===== TOOLBAR TOGGLES ===== */
$("tb-binder").addEventListener("click", () => $("binder-colonna").classList.toggle("chiusa"));
/* Su schermo stretto il Binder copre il contenuto: parte chiuso e si richiude
   appena si sceglie un documento, altrimenti resta davanti a quello che serve. */
const SCHERMO_STRETTO = window.matchMedia("(max-width:760px)");
function adattaBinderAlloSchermo() {
  $("binder-colonna").classList.toggle("chiusa", SCHERMO_STRETTO.matches);
}
adattaBinderAlloSchermo();
SCHERMO_STRETTO.addEventListener("change", adattaBinderAlloSchermo);
$("tb-inspector").addEventListener("click", () => $("inspector-colonna").classList.toggle("chiusa"));
$("tb-voce").addEventListener("click", (e) => {
  e.stopPropagation();
  $("regolazioni").classList.toggle("aperta");
  $("tb-voce").setAttribute("aria-expanded", $("regolazioni").classList.contains("aperta") ? "true" : "false");
});
$("tb-nuovo-doc").addEventListener("click", () => aggiungiDocumento());
$("tb-nuova-cart").addEventListener("click", () => aggiungiCartella());
$("tb-importa").addEventListener("click", () => $("file-importa").click());
$("file-importa").addEventListener("change", (evento) => importaDocumenti(evento.target.files));
$("tb-registra").addEventListener("click", () => apriTrascrizione());
document.addEventListener("click", (e) => {
  if (!$("regolazioni").contains(e.target) && e.target !== $("tb-voce")) {
    $("regolazioni").classList.remove("aperta");
    $("tb-voce").setAttribute("aria-expanded", "false");
  }
});

/* ===== BINDER ===== */
let binder = { items: [], attivo: null };
let collassati = {};

async function caricaBinder() {
  const r = await fetch("/binder");
  binder = await r.json();
  renderAlbero();
  if (binder.attivo) apriDocumento(binder.attivo);
}

function renderAlbero() {
  const cont = $("binder-albero");
  cont.innerHTML = "";
  renderNodi(cont, binder.items, 0);
}

function renderNodi(cont, items, profondita) {
  for (const item of items) {
    const riga = document.createElement("div");
    riga.className = "nodo" + (binder.attivo === item.id ? " attivo" : "");
    riga.style.paddingLeft = (profondita * 14 + 4) + "px";
    riga.dataset.id = item.id;

    if (item.tipo === "cartella") {
      const collassata = collassati[item.id];
      const freccia = document.createElement("span");
      freccia.className = "freccia" + (collassata ? "" : " ruota");
      freccia.textContent = "\u25B6";
      freccia.onclick = (e) => { e.stopPropagation(); collassati[item.id] = !collassata; renderAlbero(); };
      riga.appendChild(freccia);

      const icona = document.createElement("span");
      icona.className = "icona";
      icona.textContent = collassata ? "\uD83D\uDCC1" : "\uD83D\uDCC2";
      riga.appendChild(icona);
    } else {
      const spazio = document.createElement("span");
      spazio.className = "freccia";
      riga.appendChild(spazio);
      const icona = document.createElement("span");
      icona.className = "icona";
      icona.textContent = "\uD83D\uDCC4";
      riga.appendChild(icona);
    }

    const nome = document.createElement("span");
    nome.className = "nome";
    nome.textContent = item.nome;
    riga.appendChild(nome);

    const azioni = document.createElement("span");
    azioni.style.cssText = "display:none;gap:2px;margin-left:4px;";
    const btnRinomina = document.createElement("button");
    btnRinomina.textContent = "\u270F";
    btnRinomina.style.cssText = "width:auto;padding:2px 5px;font-size:10px;";
    btnRinomina.onclick = (e) => { e.stopPropagation(); rinominaNodo(item.id); };
    const btnElimina = document.createElement("button");
    btnElimina.textContent = "\u2716";
    btnElimina.style.cssText = "width:auto;padding:2px 5px;font-size:10px;";
    btnElimina.onclick = (e) => { e.stopPropagation(); eliminaNodo(item.id); };
    azioni.appendChild(btnRinomina);
    azioni.appendChild(btnElimina);
    riga.appendChild(azioni);

    riga.onmouseenter = () => azioni.style.display = "flex";
    riga.onmouseleave = () => azioni.style.display = "none";

    riga.onclick = () => {
      if (item.tipo === "documento") {
        apriDocumento(item.id);
      } else {
        collassati[item.id] = !collassati[item.id];
        renderAlbero();
      }
    };
    riga.ondblclick = (e) => { e.stopPropagation(); rinominaNodo(item.id); };

    cont.appendChild(riga);

    if (item.tipo === "cartella" && !collassati[item.id] && item.figli) {
      const figliDiv = document.createElement("div");
      figliDiv.className = "figli";
      renderNodi(figliDiv, item.figli, profondita + 1);
      cont.appendChild(figliDiv);
    }
  }
}

async function rinominaNodo(id) {
  const item = trovaNodo(binder.items, id);
  if (!item) return;
  const nuovo = prompt("Nuovo nome:", item.nome);
  if (!nuovo || nuovo === item.nome) return;
  item.nome = nuovo;
  await salvaBinder();
  renderAlbero();
}

async function eliminaNodo(id) {
  if (!confirm("Eliminare questo elemento?")) return;
  eliminaDaAlbero(binder.items, id);
  if (binder.attivo === id) {
    binder.attivo = null;
    $("testo").value = "";
    $("specchio").innerHTML = "";
    parole = [];
    $("play").disabled = true;
    $("stato_testo").textContent = "nessun documento aperto";
  }
  await salvaBinder();
  renderAlbero();
}

function trovaNodo(items, id) {
  for (const item of items) {
    if (item.id === id) return item;
    if (item.tipo === "cartella" && item.figli) {
      const t = trovaNodo(item.figli, id);
      if (t) return t;
    }
  }
  return null;
}

function eliminaDaAlbero(items, id) {
  for (let i = 0; i < items.length; i++) {
    if (items[i].id === id) { items.splice(i, 1); return true; }
    if (items[i].tipo === "cartella" && items[i].figli) {
      if (eliminaDaAlbero(items[i].figli, id)) return true;
    }
  }
  return false;
}

function trovaPadreNodo(items, id) {
  for (const item of items) {
    if (item.tipo === "cartella" && item.figli) {
      for (const figlio of item.figli) {
        if (figlio.id === id) return item;
      }
      const t = trovaPadreNodo(item.figli, id);
      if (t) return t;
    }
  }
  return null;
}

async function aggiungiDocumento() {
  const nome = prompt("Nome del documento:", "Nuovo documento");
  if (!nome) return;
  await creaDocumentoConTesto(nome, "");
}

function destinazioneNuovoDocumento() {
  return binder.attivo ? (trovaPadreNodo(binder.items, binder.attivo) || { figli: binder.items }) : { figli: binder.items };
}

async function creaDocumentoConTesto(nome, testo) {
  const padre = destinazioneNuovoDocumento();
  const nuovo = { id: Math.random().toString(36).slice(2, 10), tipo: "documento", nome, testo };
  padre.figli.push(nuovo);
  renderAlbero();
  apriDocumento(nuovo.id);
  // Rendiamo il documento editabile subito; il salvataggio può completarsi in
  // seguito senza rischiare di cancellare i primi caratteri digitati.
  await salvaBinder();
  return nuovo;
}

async function importaDocumenti(listaFile) {
  const file = Array.from(listaFile || []);
  if (!file.length) return;
  $("tb-importa").disabled = true;
  const errori = [];
  for (const documento of file) {
    try {
      stato("importazione di " + documento.name + "...", "attesa");
      const risposta = await fetch("/importa?nome=" + encodeURIComponent(documento.name), {
        method: "POST",
        headers: { "Content-Type": "application/octet-stream" },
        body: documento,
      });
      const risultato = await risposta.json();
      if (!risposta.ok) throw new Error(risultato.errore || "importazione non riuscita");
      await creaDocumentoConTesto(risultato.nome, risultato.testo);
    } catch (errore) {
      errori.push(documento.name + ": " + errore.message);
    }
  }
  $("file-importa").value = "";
  $("tb-importa").disabled = false;
  if (errori.length) {
    stato("alcuni documenti non sono stati importati", "errore");
    alert(errori.join("\n"));
  } else {
    stato(file.length + (file.length === 1 ? " documento importato" : " documenti importati"), "pronto");
  }
}

async function aggiungiCartella() {
  const nome = prompt("Nome della cartella:", "Nuova cartella");
  if (!nome) return;
  const padre = binder.attivo ? (trovaPadreNodo(binder.items, binder.attivo) || { figli: binder.items }) : { figli: binder.items };
  const nuova = { id: Math.random().toString(36).slice(2, 10), tipo: "cartella", nome, figli: [] };
  padre.figli.push(nuova);
  await salvaBinder();
  renderAlbero();
}

let codaSalvataggioBinder = Promise.resolve(true);

async function salvaBinder() {
  binder.attivo = attivoId || null;
  const snapshot = JSON.stringify(binder);
  codaSalvataggioBinder = codaSalvataggioBinder
    .then(async () => {
      const risposta = await fetch("/binder", { method: "POST", body: snapshot });
      if (!risposta.ok) throw new Error("salvataggio rifiutato");
      return true;
    })
    .catch((errore) => {
      stato("salvataggio non riuscito: " + errore.message, "errore");
      return false;
    });
  return await codaSalvataggioBinder;
}

let attivoId = null;

function apriDocumento(id) {
  if (playing) ferma();
  const item = trovaNodo(binder.items, id);
  if (!item || item.tipo !== "documento") return;
  attivoId = id;
  binder.attivo = id;
  $("testo").value = item.testo || "";
  $("specchio").innerHTML = "";
  parole = [];
  paginaEvidenziata = -1;
  $("play").disabled = true;
  $("toolbar-titolo").textContent = item.nome;
  renderAlbero();
  aggiornaConteggio();
  generaSubito();
}

function aggiornaConteggio() {
  const testo = $("testo").value.trim();
  const n = testo ? testo.split(/\s+/).length : 0;
  $("conteggio").textContent = n + " parole";
  $("footer-parole").textContent = n + " parole";
}

function salvaTestoAttivo() {
  if (!attivoId) return;
  const item = trovaNodo(binder.items, attivoId);
  if (item) item.testo = $("testo").value;
  clearTimeout(window._timerSalvaBinder);
  window._timerSalvaBinder = setTimeout(salvaBinder, 500);
}

/* ===== AUDIO ===== */
let ctx, gain, buffer, src, startedAt = 0, startOffset = 0, playing = false;
let timerAggiornamento = null;
let pausedAt = 0, stoppatoManualmente = false;

function creaControllo(el, { onChange }) {
  el.addEventListener("input", () => onChange(Number(el.value)));
  el.addEventListener("change", () => {
    clearTimeout(timerAggiornamento);
    generaAudio();
  });
  return {
    get: () => Number(el.value),
    set: (nv) => { el.value = nv; onChange(nv); },
  };
}

const m = {};
m.rate = creaControllo($("rate"), { onChange: (v) => { $("rate_out").textContent = v; richiediAggiornamento(); }});
m.pitch = creaControllo($("pitch"), { onChange: (v) => { $("pitch_out").textContent = v; richiediAggiornamento(); }});
m.genere = creaControllo($("genere"), { onChange: (v) => { $("genere_out").textContent = v; richiediAggiornamento(); }});
const volumeSalvato = Math.max(0, Math.min(150, Number(localStorage.getItem("memonote.volume") || 100)));
$("volume").value = volumeSalvato;
m.volume = creaControllo($("volume"), { onChange: (v) => {
  $("volume_out").textContent = v + "%";
  localStorage.setItem("memonote.volume", String(v));
  if (gain) gain.gain.value = v / 100;
  if (window.memoAudioAttivo) window.memoAudioAttivo.volume = Math.min(1, v / 100);
}});
m.volume.set(volumeSalvato);

const PRESET_BASE = [
  { nome: "Luca", categoria: "uomo", rate: 0, pitch: 0, genere: 20 },
  { nome: "Marco", categoria: "uomo", rate: -10, pitch: -20, genere: 10 },
  { nome: "Davide", categoria: "uomo", rate: 20, pitch: 10, genere: 25 },
  { nome: "Sara", categoria: "donna", rate: 0, pitch: 0, genere: 90 },
  { nome: "Giulia", categoria: "donna", rate: -10, pitch: -10, genere: 80 },
  { nome: "Elena", categoria: "donna", rate: 20, pitch: 15, genere: 95 },
];

let catalogoVoci = {};
const VOCI_PREDEFINITE = {
  it: "it-IT-IsabellaNeural", fr: "fr-FR-EloiseNeural", en: "en-US-JennyNeural",
  es: "es-ES-ElviraNeural", de: "de-DE-KatjaNeural", pt: "pt-PT-RaquelNeural",
  el: "el-GR-AthinaNeural", ru: "ru-RU-SvetlanaNeural", ar: "ar-SA-ZariyahNeural",
};
const VERSIONE_VOCE_PREDEFINITA = "memonote.voce-predefinita.isabella.v1";

function preferenzeVoci() { return JSON.parse(localStorage.getItem("preferenzeVoci") || "{}"); }

function applicaNuovaVocePredefinita() {
  if (localStorage.getItem(VERSIONE_VOCE_PREDEFINITA)) return;
  const preferenze = preferenzeVoci();
  preferenze.it = VOCI_PREDEFINITE.it;
  localStorage.setItem("preferenzeVoci", JSON.stringify(preferenze));
  localStorage.setItem(VERSIONE_VOCE_PREDEFINITA, "1");
}

function popolaVoci(categoriaPreferita = "") {
  const lingua = $("lingua").value;
  const voci = catalogoVoci[lingua] || [];
  const preferenze = preferenzeVoci();
  const attuale = preferenze[lingua] || $("voce").value || VOCI_PREDEFINITE[lingua];
  $("voce").innerHTML = "";
  for (const voce of voci) {
    const opt = document.createElement("option");
    opt.value = voce.id;
    opt.textContent = voce.nome + " · " + (voce.genere === "uomo" ? "uomo" : "donna");
    $("voce").appendChild(opt);
  }
  const richiesta = voci.find((voce) => voce.id === attuale && (!categoriaPreferita || voce.genere === categoriaPreferita))
    || voci.find((voce) => voce.genere === categoriaPreferita)
    || voci.find((voce) => voce.id === VOCI_PREDEFINITE[lingua])
    || voci[0];
  if (richiesta) $("voce").value = richiesta.id;
}

async function caricaVoci() {
  const risposta = await fetch("/voci");
  if (!risposta.ok) throw new Error("catalogo voci non disponibile");
  catalogoVoci = await risposta.json();
  applicaNuovaVocePredefinita();
  popolaVoci(filtroGenere);
  if ($("testo").value.trim()) generaSubito();
}

function presetPersonalizzati() { return JSON.parse(localStorage.getItem("presetPersonalizzati") || "[]"); }
let filtroGenere = "donna";

function popolaTendina() {
  const select = $("preset");
  const attuale = select.value;
  const tutti = PRESET_BASE.concat(presetPersonalizzati()).filter((p) => p.categoria === filtroGenere);
  select.innerHTML = "";
  for (const p of tutti) {
    const opt = document.createElement("option");
    opt.value = p.nome; opt.textContent = p.nome;
    select.appendChild(opt);
  }
  if (tutti.some((p) => p.nome === attuale)) select.value = attuale;
}

function applicaPreset(nome) {
  const p = PRESET_BASE.concat(presetPersonalizzati()).find((p) => p.nome === nome);
  if (!p) return;
  popolaVoci(p.categoria);
  m.rate.set(p.rate); m.pitch.set(p.pitch); m.genere.set(p.genere);
  generaSubito();
}

function impostaFiltroGenere(cat) {
  filtroGenere = cat;
  $("filtro-genere").setAttribute("aria-checked", cat === "donna");
  popolaTendina();
  if ($("preset").value) applicaPreset($("preset").value);
}
impostaFiltroGenere(filtroGenere);
$("preset").addEventListener("change", (e) => applicaPreset(e.target.value));
$("voce").addEventListener("change", () => {
  const preferenze = preferenzeVoci();
  preferenze[$("lingua").value] = $("voce").value;
  localStorage.setItem("preferenzeVoci", JSON.stringify(preferenze));
  generaSubito();
});
$("filtro-genere").addEventListener("click", () => impostaFiltroGenere(filtroGenere === "uomo" ? "donna" : "uomo"));
$("filtro-genere").addEventListener("keydown", (e) => {
  if (e.key === "Enter" || e.key === " ") { e.preventDefault(); $("filtro-genere").click(); }
});

$("salva-preset").addEventListener("click", () => {
  const nome = prompt("Nome della voce personalizzata:");
  if (!nome) return;
  const categoria = confirm("Salvarla nella lista UOMO?\n(Annulla per salvarla come DONNA)") ? "uomo" : "donna";
  const personalizzate = presetPersonalizzati();
  personalizzate.push({ nome, categoria, rate: m.rate.get(), pitch: m.pitch.get(), genere: m.genere.get() });
  localStorage.setItem("presetPersonalizzati", JSON.stringify(personalizzate));
  impostaFiltroGenere(categoria);
  $("preset").value = nome;
});

function posizioneCorrente() { return playing ? startOffset + (ctx.currentTime - startedAt) : startOffset; }

function avvia(offset) {
  if (src) { try { src.stop(); } catch (e) {} }
  src = ctx.createBufferSource(); src.buffer = buffer; src.connect(gain);
  src.start(0, offset % src.buffer.duration);
  startedAt = ctx.currentTime; startOffset = offset; playing = true; stoppatoManualmente = false;
  src.onended = () => { playing = false; if (!stoppatoManualmente) pausedAt = 0; aggiornaBottonePlay(); };
}

function ferma() {
  pausedAt = posizioneCorrente(); stoppatoManualmente = true;
  if (src) { try { src.stop(); } catch (e) {} }
  playing = false;
}

function aggiornaBottonePlay() { $("play").textContent = playing ? "\u25A0 Stop" : "\u25B6 Start"; }
function stato(testo, classe) { $("stato_testo").textContent = testo; $("led").className = "led" + (classe ? " " + classe : ""); }

let parole = [];
let paginaEvidenziata = -1;

function escapeHtml(s) { return s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;"); }

function evidenzia(p) {
  const testoEl = $("testo");
  const testo = testoEl.value;
  $("specchio").innerHTML =
    escapeHtml(testo.slice(0, p.da)) +
    '<mark id="parola-attuale">' + escapeHtml(testo.slice(p.da, p.a)) + "</mark>" +
    escapeHtml(testo.slice(p.a));
  const mark = document.getElementById("parola-attuale");
  if (mark && (mark.offsetTop < testoEl.scrollTop || mark.offsetTop + mark.offsetHeight > testoEl.scrollTop + testoEl.clientHeight)) {
    testoEl.scrollTop = mark.offsetTop - testoEl.clientHeight / 2;
  }
}

function evidenziaCiclo() {
  if (playing) {
    const t = posizioneCorrente();
    const indice = parole.findIndex((p) => t >= p.inizio && t < p.fine);
    if (indice !== -1 && indice !== paginaEvidenziata) { paginaEvidenziata = indice; evidenzia(parole[indice]); }
  }
  requestAnimationFrame(evidenziaCiclo);
}
requestAnimationFrame(evidenziaCiclo);

$("testo").addEventListener("scroll", () => { $("specchio").scrollTop = $("testo").scrollTop; $("specchio").scrollLeft = $("testo").scrollLeft; });



$("testo").addEventListener("dblclick", () => {
  if ($("play").disabled) return;
  const pos = $("testo").selectionStart;
  const p = parole.find((p) => pos >= p.da && pos < p.a) || parole.find((p) => p.da >= pos);
  if (!p) return;
  pausedAt = p.inizio; avvia(pausedAt); aggiornaBottonePlay();
});

/* ===== MEMOREPETITION ===== */
const MEMO_DEFAULT = {
  contentMode: "text", listeningMode: "normal", visualMode: "visual",
  taglio: "auto", velocita: 1, pausa: 3, sorgente: "tts",
};
const MEMO_MODE_DEFAULTS = {
  poetry: { newBlockRepeats: 2, linkRepeats: 2, cumulativeRepeats: 1, fullTextRepeats: 1 },
  quran: { variant: "3x3", ayahRepeats: 3, linkRepeats: 3, cumulativeRepeats: 3, segmentRepeats: 3 },
  text: { newBlockRepeats: 1, linkRepeats: 1, cumulativeRepeats: 1, fullTextRepeats: 1 },
  scientific: { recallPause: 8, askRelationships: true, includeApplication: true },
  mathematics: { responsePause: 8, predictNextStep: true, showStepByStep: true, includeMixedProblem: true },
  language: {
    variant: "sentence", audioRepeats: 1, responsePause: 5,
    showTranslation: true, recallWithoutText: true, includeProduction: true,
    includeTransfer: true, nativeLanguage: "Italiano", targetLanguage: "",
  },
  custom: { sequence: "", hideTextPause: 8 },
};
const MEMO_LABEL = {
  poetry: "Poesia", quran: "Corano / Hifz", text: "Testo / Discorso",
  scientific: "Scientifico", mathematics: "Matematica", language: "Lingua",
  custom: "Personalizzato",
};
// Il rinforzo per coppia vale dove l'ordine è verbatim (vedi learning_modes/transitions.py).
// Personalizzato ne resta fuori di proposito: la sequenza l'ha scritta l'utente e
// inserirci passi non richiesti la tradirebbe.
const MEMO_MODI_CON_RINFORZO = ["poetry", "quran", "text"];
// La voce registrata invece serve ovunque il passo sia testo da ripetere, e
// Personalizzato produce esattamente gli stessi passi di Poesia.
const MEMO_MODI_VOCE_PERSONALE = ["poetry", "quran", "text", "custom"];
let modalitaApp = "scrivi";
let memoState = null;
let memoModificaAttiva = false;
let memoBozzaTesto = "";
let memoBozzaIndice = null;
let memoRecorder = null;
let memoRecorderStream = null;
let memoRecorderChunks = [];
let memoRecordingStartedAt = 0;
let memoRecordingTimer = null;
let memoSession = nuovaMemoSession();

function nuovaMemoSession() {
  return {
    playing: false, paused: false, piano: [], indice: 0, token: 0,
    timer: null, audio: null, objectUrl: null, parole: [], coda: [],
    segmentIndex: 0, segmentDone: false, sleepStartedAt: 0,
    currentStep: null, stepRepeat: 0, waitingForUser: false,
    feedbackVisible: false, unitaInCorso: null, transizioni: {},
  };
}

function normalizzaImpostazioniMemo(salvate = {}) {
  const legacy = salvate.modalita;
  const contentMode = salvate.contentMode || "text";
  const listeningMode = salvate.listeningMode
    || (legacy === "loop" ? "loop" : legacy === "sonno" ? "sleep" : "normal");
  const modeParameters = {};
  Object.entries(MEMO_MODE_DEFAULTS).forEach(([mode, defaults]) => {
    modeParameters[mode] = { ...defaults, ...(salvate.modeParameters?.[mode] || {}) };
  });
  // I dati legacy vengono conservati nel Binder, ma non guidano i nuovi motori.
  return { ...MEMO_DEFAULT, ...salvate, contentMode, listeningMode, modeParameters };
}

function documentoAttivo() {
  const item = attivoId ? trovaNodo(binder.items, attivoId) : null;
  return item?.tipo === "documento" ? item : null;
}

function unitaNuova(testo, precedente = null) {
  return {
    testo,
    ripetizioni: precedente?.ripetizioni || 0,
    padronanza: precedente?.padronanza || 0,
    livello: precedente?.livello || 0,
    prossimaRevisione: precedente?.prossimaRevisione || 0,
    ultimaValutazione: precedente?.ultimaValutazione || null,
    clip: precedente?.clip || null,
  };
}

async function preparaMemo(forza = false) {
  const item = documentoAttivo();
  if (!item) {
    memoState = null;
    renderMemo();
    return;
  }
  // Se l'editor è rimasto vuoto dopo una chiusura improvvisa ma esistono già
  // unità MemoRepetition, ricostruiamo la sorgente senza perdere il lavoro.
  if (!String(item.testo || "").trim() && item.memo?.unita?.length) {
    const separatore = item.memo.impostazioni?.taglio === "personalizzata" ? "\n*\n" : "\n";
    item.testo = item.memo.testoSorgente
      || item.memo.unita.map((unita) => unita.testo).filter(Boolean).join(separatore);
    item.memo.testoSorgente = item.testo;
    $("testo").value = item.testo;
    aggiornaConteggio();
    await salvaBinder();
  }
  if (!String(item.testo || "").trim()) {
    memoState = null;
    renderMemo();
    return;
  }
  const precedente = item.memo || null;
  const impostazioni = normalizzaImpostazioniMemo(precedente?.impostazioni || {});
  if (forza || !precedente || precedente.testoSorgente !== item.testo) {
    const query = new URLSearchParams({
      taglio: impostazioni.taglio,
      tipo: impostazioni.contentMode,
    });
    const risposta = await fetch("/memo/prepara?" + query, { method: "POST", body: item.testo });
    const risultato = await risposta.json();
    if (!risposta.ok) throw new Error(risultato.errore || "divisione del testo non riuscita");
    const vecchie = new Map((precedente?.unita || []).map((unita) => [unita.testo, unita]));
    item.memo = {
      testoSorgente: item.testo,
      corrente: Math.min(precedente?.corrente || 0, Math.max(0, risultato.unita.length - 1)),
      impostazioni,
      unita: risultato.unita.map((testo) => unitaNuova(testo, vecchie.get(testo))),
    };
    await salvaBinder();
  } else {
    item.memo.impostazioni = impostazioni;
  }
  memoState = item.memo;
  renderMemo();
  await aggiornaStatoRegistrazione();
  await mostraCartellaArchivio();
}

async function impostaModalitaApp(modalita) {
  if (modalita === modalitaApp && modalita !== "memo") return;
  if (modalita === "memo") {
    if (playing) { ferma(); aggiornaBottonePlay(); }
    salvaTestoAttivo();
    modalitaApp = "memo";
    $("memo-shell").hidden = false;
    document.querySelector(".layout").hidden = true;
    $("tb-scrivi").classList.remove("attiva");
    $("tb-memo").classList.add("attiva");
    $("tb-scrivi").setAttribute("aria-selected", "false");
    $("tb-memo").setAttribute("aria-selected", "true");
    ["tb-binder", "tb-nuovo-doc", "tb-nuova-cart", "tb-importa", "tb-registra", "tb-inspector"].forEach((id) => $(id).disabled = true);
    localStorage.setItem("memonote.modalita", "memo");
    try { await preparaMemo(false); }
    catch (errore) { memoState = null; renderMemo(); statoMemo("Errore: " + errore.message); }
    return;
  }
  if (memoModificaAttiva) {
    await salvaTestoUnitaMemo("Modifiche salvate");
    memoModificaAttiva = false;
    memoBozzaIndice = null;
  }
  memoStop(true);
  modalitaApp = "scrivi";
  $("memo-shell").hidden = true;
  document.querySelector(".layout").hidden = false;
  $("tb-scrivi").classList.add("attiva");
  $("tb-memo").classList.remove("attiva");
  $("tb-scrivi").setAttribute("aria-selected", "true");
  $("tb-memo").setAttribute("aria-selected", "false");
  ["tb-binder", "tb-nuovo-doc", "tb-nuova-cart", "tb-importa", "tb-registra", "tb-inspector"].forEach((id) => $(id).disabled = false);
  const item = documentoAttivo();
  $("toolbar-titolo").textContent = item?.nome || "MemoNote";
  localStorage.setItem("memonote.modalita", "scrivi");
}

function renderMemo() {
  const item = documentoAttivo();
  const disponibile = Boolean(item && memoState?.unita?.length);
  $("memo-vuoto").hidden = disponibile;
  $("memo-mode-picker").hidden = !disponibile;
  $("memo-grid").hidden = !disponibile;
  $("memo-modifica").disabled = !disponibile;
  $("memo-sincronizza").disabled = !item;
  $("memo-titolo").textContent = item?.nome || "Nessun documento selezionato";
  $("toolbar-titolo").textContent = item ? item.nome + " · MemoRepetition" : "MemoNote · MemoRepetition";
  if (!disponibile) {
    memoModificaAttiva = false;
    memoBozzaTesto = "";
    memoBozzaIndice = null;
    return;
  }

  memoState.corrente = Math.max(0, Math.min(memoState.corrente || 0, memoState.unita.length - 1));
  const settings = normalizzaImpostazioniMemo(memoState.impostazioni);
  memoState.impostazioni = settings;
  const step = !memoModificaAttiva && memoSession.currentStep;
  const coda = step?.blockIndexes?.length ? step.blockIndexes : [unitaMostrata()];
  const testoUnita = coda.map((indice) => memoState.unita[indice]?.testo || "").join("\n");
  const feedbackContent = step?.metadata?.target || step?.content || "";
  const testo = step
    ? (step.hideText && !memoSession.feedbackVisible ? "Testo nascosto · richiama senza guardare" : feedbackContent)
    : testoUnita;
  $("memo-testo").textContent = testo;
  $("memo-testo").hidden = memoModificaAttiva;
  document.querySelector(".memo-player").classList.toggle("solo-audio", settings.visualMode === "audio" && memoSession.playing);
  $("memo-step-instruction").hidden = !step?.instruction || memoModificaAttiva;
  $("memo-step-instruction").textContent = memoSession.feedbackVisible
    ? "Confronta la tua risposta con il contenuto mostrato, poi continua."
    : step?.instruction || "";
  $("memo-continua").hidden = !memoSession.waitingForUser;
  $("memo-testo-editor").hidden = !memoModificaAttiva;
  $("memo-azioni-taglio").hidden = !memoModificaAttiva;
  $("memo-modifica").innerHTML = memoModificaAttiva ? "&#10005; Fine modifica" : "&#9998; Modifica";
  $("memo-edit-help").textContent = memoModificaAttiva
    ? "Posiziona il cursore nel testo e premi Dividi qui, oppure usa i pulsanti Unisci."
    : "Modifica o dividi direttamente il testo mostrato qui sotto.";
  if (memoModificaAttiva) {
    if (memoBozzaIndice !== unitaMostrata()) {
      memoBozzaIndice = unitaMostrata();
      memoBozzaTesto = memoState.unita[unitaMostrata()].testo;
    }
    $("memo-testo-editor").value = memoBozzaTesto;
  }
  $("memo-unisci-prima").disabled = unitaMostrata() === 0;
  $("memo-unisci-dopo").disabled = unitaMostrata() >= memoState.unita.length - 1;
  $("memo-play").disabled = memoModificaAttiva;
  $("memo-modo-label").textContent = step?.label
    ? `${MEMO_LABEL[settings.contentMode]} · ${step.label}`
    : MEMO_LABEL[settings.contentMode] || settings.contentMode;
  document.querySelectorAll("[data-learning-mode]").forEach((button) => {
    const attiva = button.dataset.learningMode === settings.contentMode;
    button.classList.toggle("attiva", attiva);
    button.setAttribute("aria-checked", attiva ? "true" : "false");
  });
  document.querySelectorAll("[data-mode-settings]").forEach((panel) => {
    panel.hidden = panel.dataset.modeSettings !== settings.contentMode;
  });
  $("memo-unita-nav").innerHTML = memoState.unita.map((unita, indice) =>
    `<button data-memo-unit="${indice}" class="${indice === unitaMostrata() ? "attiva" : ""} ${unita.padronanza > 0 ? "completata" : ""}" title="Unità ${indice + 1}">${indice + 1}</button>`
  ).join("");
  const porzione = porzioneMemo();
  [["memo-da", porzione.da + 1], ["memo-a", porzione.a + 1]].forEach(([id, valore]) => {
    const campo = $(id);
    campo.max = porzione.totale;
    if (document.activeElement !== campo) campo.value = valore;
  });
  const unitaScelte = porzione.a - porzione.da + 1;
  $("memo-porzione-nota").textContent = unitaScelte === porzione.totale
    ? `tutte le ${porzione.totale} unità`
    : `${unitaScelte} unità su ${porzione.totale}`;
  $("memo-progresso").textContent = `Unità ${unitaMostrata() + 1} di ${memoState.unita.length}`;
  const completate = memoState.unita.filter((unita) => unita.padronanza > 0).length;
  const ascolti = memoState.unita.reduce((totale, unita) => totale + (unita.ripetizioni || 0), 0);
  const ripetizionePasso = step?.repetitions > 1
    ? ` · ripetizione ${memoSession.stepRepeat + 1}/${step.repetitions}` : "";
  $("memo-sessione").textContent = `${completate}/${memoState.unita.length} avviate · ${ascolti} azioni${ripetizionePasso}`;
  $("memo-ascolto").value = settings.listeningMode;
  $("memo-visualizzazione").value = settings.visualMode;
  $("memo-taglio").value = settings.taglio;
  $("memo-velocita").value = settings.velocita;
  $("memo-pausa").value = settings.pausa;
  $("memo-sorgente").value = settings.sorgente;
  $("memo-velocita-out").textContent = Number(settings.velocita).toFixed(2) + "×";
  $("memo-pausa-out").textContent = settings.pausa + " s";
  const parameters = settings.modeParameters[settings.contentMode] || {};
  if (settings.contentMode === "poetry") {
    $("memo-poetry-new").value = parameters.newBlockRepeats;
    $("memo-poetry-link").value = parameters.linkRepeats;
    $("memo-poetry-cumulative").value = parameters.cumulativeRepeats;
    $("memo-poetry-full").value = parameters.fullTextRepeats;
  } else if (settings.contentMode === "quran") {
    $("memo-quran-variant").value = parameters.variant;
    $("memo-quran-ayah").value = parameters.ayahRepeats;
    $("memo-quran-link").value = parameters.linkRepeats;
    $("memo-quran-cumulative").value = parameters.cumulativeRepeats;
    document.querySelectorAll("[data-quran-custom]").forEach((input) => input.disabled = parameters.variant !== "custom");
  } else if (settings.contentMode === "text") {
    $("memo-text-new").value = parameters.newBlockRepeats;
    $("memo-text-link").value = parameters.linkRepeats;
    $("memo-text-cumulative").value = parameters.cumulativeRepeats;
    $("memo-text-full").value = parameters.fullTextRepeats;
  } else if (settings.contentMode === "scientific") {
    $("memo-scientific-pause").value = parameters.recallPause;
    $("memo-scientific-relations").checked = Boolean(parameters.askRelationships);
    $("memo-scientific-application").checked = Boolean(parameters.includeApplication);
  } else if (settings.contentMode === "mathematics") {
    $("memo-math-pause").value = parameters.responsePause;
    $("memo-math-predict").checked = Boolean(parameters.predictNextStep);
    $("memo-math-step").checked = Boolean(parameters.showStepByStep);
    $("memo-math-mixed").checked = Boolean(parameters.includeMixedProblem);
  } else if (settings.contentMode === "language") {
    $("memo-language-variant").value = parameters.variant;
    $("memo-language-native").value = parameters.nativeLanguage;
    $("memo-language-target").value = parameters.targetLanguage;
    $("memo-language-audio").value = parameters.audioRepeats;
    $("memo-language-pause").value = parameters.responsePause;
    $("memo-language-translation").checked = Boolean(parameters.showTranslation);
    $("memo-language-recall").checked = Boolean(parameters.recallWithoutText);
    $("memo-language-production").checked = Boolean(parameters.includeProduction);
    $("memo-language-transfer").checked = Boolean(parameters.includeTransfer);
  } else if (settings.contentMode === "custom") {
    if (document.activeElement !== $("memo-custom-sequence")) $("memo-custom-sequence").value = parameters.sequence || "";
    $("memo-custom-pause").value = parameters.hideTextPause;
  }
  const divisionLabels = {
    poetry: "Divisione per versi", quran: "Divisione per ayah", text: "Divisione per unità semantiche",
    scientific: "Divisione per concetti", mathematics: "Divisione per problemi / passaggi", language: "Divisione per frasi / parole",
    custom: "Divisione per righe",
  };
  $("memo-taglio-label").textContent = divisionLabels[settings.contentMode] || "Divisione testo";
  $("memo-play").innerHTML = memoSession.playing && !memoSession.paused ? "&#8545;" : "&#9654;";
  document.querySelectorAll("[data-memo-unit]").forEach((bottone) => bottone.onclick = async () => await selezionaUnitaMemo(Number(bottone.dataset.memoUnit)));
  // Con centinaia di unità quella in corso finirebbe fuori dalla riga scorrevole.
  // Si sposta solo la barra: scrollIntoView trascinerebbe anche la pagina.
  const barraUnita = $("memo-unita-nav");
  const numeroAttivo = barraUnita.querySelector(".attiva");
  if (numeroAttivo && barraUnita.scrollWidth > barraUnita.clientWidth) {
    barraUnita.scrollLeft =
      numeroAttivo.offsetLeft - (barraUnita.clientWidth - numeroAttivo.offsetWidth) / 2;
  }
}

function debugMemoAbilitato() {
  return new URLSearchParams(location.search).get("debug") === "1"
    || localStorage.getItem("memonote.debug") === "1";
}

function aggiornaDebugMemo(piano) {
  const debug = $("memo-debug");
  debug.hidden = !debugMemoAbilitato();
  if (debug.hidden) return;
  const mode = memoState?.impostazioni?.contentMode || "";
  const righe = [`MODE: ${mode.toUpperCase()}`, ""];
  piano.forEach((step, index) => {
    const repeats = Number(step.repetitions || 1) > 1 ? ` ×${step.repetitions}` : "";
    righe.push(`${String(index + 1).padStart(2, "0")} ${step.label || step.type}${repeats} [${step.type}]`);
  });
  $("memo-debug-sequence").textContent = righe.join("\n");
}

function focusEditorMemo(posizione = null) {
  requestAnimationFrame(() => {
    const editor = $("memo-testo-editor");
    editor.focus();
    if (posizione !== null) editor.setSelectionRange(posizione, posizione);
  });
}

function applicaBozzaMemo() {
  if (!memoState || !memoModificaAttiva) return false;
  const testo = String(memoBozzaTesto || "").trim();
  if (!testo) {
    statoMemo("L'unità non può essere vuota");
    focusEditorMemo();
    return false;
  }
  const unita = memoState.unita[memoState.corrente];
  if (unita.testo !== testo && unita.clip) {
    unita.clip = null;
    memoState.impostazioni.sorgente = "tts";
  }
  unita.testo = testo;
  memoBozzaTesto = testo;
  return true;
}

async function persistiStrutturaMemo(messaggio) {
  const item = documentoAttivo();
  if (!item || !memoState) return false;
  const separatore = memoState.impostazioni.taglio === "personalizzata" ? "\n*\n" : "\n";
  item.testo = memoState.unita.map((unita) => unita.testo.trim()).filter(Boolean).join(separatore);
  memoState.testoSorgente = item.testo;
  item.memo = memoState;
  $("testo").value = item.testo;
  aggiornaConteggio();
  await salvaBinder();
  renderMemo();
  statoMemo(messaggio);
  return true;
}

async function salvaTestoUnitaMemo(messaggio = "Testo salvato") {
  if (!applicaBozzaMemo()) return false;
  return await persistiStrutturaMemo(messaggio);
}

async function toggleModificaMemo() {
  if (!memoState) return;
  if (memoModificaAttiva) {
    if (!await salvaTestoUnitaMemo("Modifiche salvate")) return;
    memoModificaAttiva = false;
    memoBozzaIndice = null;
    renderMemo();
    statoMemo("Modifiche salvate");
    return;
  }
  memoStop(true);
  memoModificaAttiva = true;
  memoBozzaIndice = unitaMostrata();
  memoBozzaTesto = memoState.unita[unitaMostrata()].testo;
  renderMemo();
  focusEditorMemo(memoBozzaTesto.length);
}

async function dividiUnitaAlCursore() {
  if (!memoModificaAttiva || !memoState) return;
  const editor = $("memo-testo-editor");
  memoBozzaTesto = editor.value;
  const posizione = editor.selectionStart;
  const prima = memoBozzaTesto.slice(0, posizione).trim();
  const dopo = memoBozzaTesto.slice(posizione).trim();
  if (!prima || !dopo) {
    statoMemo("Metti il cursore tra due parole, poi premi Dividi qui");
    focusEditorMemo(posizione);
    return;
  }
  const corrente = memoState.corrente;
  const originale = memoState.unita[corrente];
  memoState.unita.splice(
    corrente,
    1,
    { ...originale, testo: prima, clip: null },
    unitaNuova(dopo),
  );
  memoState.impostazioni.taglio = "personalizzata";
  memoState.impostazioni.sorgente = "tts";
  memoBozzaIndice = corrente;
  memoBozzaTesto = prima;
  await persistiStrutturaMemo(`Unità divisa: ora sono ${memoState.unita.length}`);
  focusEditorMemo(prima.length);
}

async function unisciUnitaMemo(direzione) {
  if (!memoModificaAttiva || !memoState || !applicaBozzaMemo()) return;
  const corrente = memoState.corrente;
  const altro = corrente + direzione;
  if (altro < 0 || altro >= memoState.unita.length) {
    statoMemo(direzione < 0 ? "Non c'è un'unità precedente" : "Non c'è un'unità successiva");
    return;
  }
  const primoIndice = Math.min(corrente, altro);
  const secondoIndice = Math.max(corrente, altro);
  const prima = memoState.unita[primoIndice];
  const seconda = memoState.unita[secondoIndice];
  const unitaUnita = {
    ...prima,
    testo: `${prima.testo.trim()} ${seconda.testo.trim()}`,
    ripetizioni: Math.max(prima.ripetizioni || 0, seconda.ripetizioni || 0),
    padronanza: Math.max(prima.padronanza || 0, seconda.padronanza || 0),
    clip: null,
  };
  memoState.unita.splice(primoIndice, 2, unitaUnita);
  memoState.corrente = primoIndice;
  memoState.impostazioni.taglio = "personalizzata";
  memoState.impostazioni.sorgente = "tts";
  memoBozzaIndice = primoIndice;
  memoBozzaTesto = unitaUnita.testo;
  await persistiStrutturaMemo(`Unità unite: ora sono ${memoState.unita.length}`);
  focusEditorMemo(memoBozzaTesto.length);
}

function statoMemo(testo, live = false) {
  $("memo-stato").textContent = testo;
  $("memo-stato").classList.toggle("live", live);
}

/* Porzione da studiare. L'inizio è l'unità corrente, già collegata ai numeri e
   salvata nel documento; la fine è l'unica cosa nuova da ricordare. Senza una
   fine, ogni sessione trascinerebbe il testo fino all'ultima unità. */
/* L'unità che l'utente sta guardando: quella in riproduzione se la sessione è
   in corso, altrimenti quella scelta a mano. `memoState.corrente` resta il
   punto di partenza e non si muove da solo. */
function unitaMostrata() {
  const inCorso = memoSession.unitaInCorso;
  return Number.isInteger(inCorso) ? inCorso : (Number(memoState?.corrente) || 0);
}

function porzioneMemo() {
  const totale = memoState?.unita?.length || 0;
  if (!totale) return { da: 0, a: 0, totale: 0 };
  const da = Math.min(Math.max(0, Number(memoState.corrente) || 0), totale - 1);
  const salvata = Number(memoState.impostazioni.porzioneA);
  const a = Number.isFinite(salvata) ? Math.min(Math.max(salvata, 0), totale - 1) : totale - 1;
  return { da, a: Math.max(da, a), totale };
}

async function impostaFinePorzione(numeroUmano) {
  const { totale } = porzioneMemo();
  if (!totale) return;
  memoStop(true);
  await salvaMemoImpostazione("porzioneA", Math.min(Math.max(1, numeroUmano), totale) - 1);
}

async function studiaTuttoIlTesto() {
  const { totale } = porzioneMemo();
  if (!totale) return;
  memoStop(true);
  memoState.corrente = 0;
  await salvaMemoImpostazione("porzioneA", totale - 1);
}

async function salvaMemoImpostazione(chiave, valore) {
  if (!memoState) return;
  memoState.impostazioni[chiave] = valore;
  memoSession.piano = [];
  await salvaBinder();
  renderMemo();
}

async function salvaParametroModalita(chiave, valore) {
  if (!memoState) return;
  const mode = memoState.impostazioni.contentMode;
  memoState.impostazioni.modeParameters[mode][chiave] = valore;
  memoSession.piano = [];
  aggiornaDebugMemo([]);
  await salvaBinder();
  renderMemo();
}

async function selezionaLearningMode(mode) {
  if (!memoState || mode === memoState.impostazioni.contentMode) return;
  memoStop(true);
  memoState.impostazioni.contentMode = mode;
  await salvaBinder();
  await preparaMemo(true);
  statoMemo(`Modalità ${MEMO_LABEL[mode]} pronta`);
}

async function costruisciPianoMemo() {
  if (!memoState?.unita?.length) return [];
  const settings = normalizzaImpostazioniMemo(memoState.impostazioni);
  const porzione = porzioneMemo();
  const parametri = { ...(settings.modeParameters[settings.contentMode] || {}) };
  // Chi sceglie un pezzo vuole quel pezzo: il passo «testo completo» serve a
  // farsi un'idea d'insieme e ha senso solo quando si studia tutto.
  if (porzione.da > 0 || porzione.a < porzione.totale - 1) parametri.fullTextRepeats = 0;
  const risposta = await fetch("/memo/piano", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      mode: settings.contentMode,
      blocks: memoState.unita.map((unita) => unita.testo),
      start: porzione.da,
      end: porzione.a,
      parameters: parametri,
    }),
  });
  const risultato = await risposta.json();
  if (!risposta.ok) throw new Error(risultato.errore || "sequenza non generata");
  aggiornaDebugMemo(risultato.piano || []);
  return risultato.piano || [];
}

async function selezionaUnitaMemo(indice) {
  if (memoModificaAttiva && !await salvaTestoUnitaMemo("Unità salvata")) return;
  memoStop(true);
  memoState.corrente = Math.max(0, Math.min(indice, memoState.unita.length - 1));
  if (memoModificaAttiva) {
    memoBozzaIndice = memoState.corrente;
    memoBozzaTesto = memoState.unita[memoState.corrente].testo;
  }
  await salvaBinder();
  renderMemo();
  if (memoModificaAttiva) focusEditorMemo(memoBozzaTesto.length);
}

async function memoRestart() {
  if (!memoState?.unita?.length) return;
  memoStop(true);
  await salvaBinder();
  await memoPlayPause();
}

async function memoPlayPause() {
  if (!memoState?.unita?.length) return;
  if (memoModificaAttiva) {
    statoMemo("Termina la modifica prima di avviare l'ascolto");
    return;
  }
  if (memoSession.waitingForUser) {
    statoMemo("Completa la risposta e premi Continua");
    return;
  }
  if (memoSession.playing && !memoSession.paused) {
    memoSession.audio?.pause();
    memoSession.paused = true;
    statoMemo("In pausa");
    renderMemo();
    return;
  }
  if (memoSession.playing && memoSession.paused && memoSession.audio) {
    memoSession.paused = false;
    await memoSession.audio.play();
    statoMemo("In ascolto", true);
    renderMemo();
    return;
  }
  if (!memoSession.piano.length || memoSession.indice >= memoSession.piano.length) {
    try {
      memoSession.piano = await costruisciPianoMemo();
    } catch (errore) {
      statoMemo("Errore sequenza: " + errore.message);
      return;
    }
    if (!memoSession.piano.length) {
      statoMemo("Nessuna azione generata per questa modalità");
      return;
    }
    memoSession.indice = 0;
    memoSession.stepRepeat = 0;
    memoSession.sleepStartedAt = Date.now();
  }
  memoSession.playing = true;
  memoSession.paused = false;
  renderMemo();
  await riproduciPassoMemo();
}

async function riproduciPassoMemo() {
  if (!memoSession.playing || !memoState) return;
  const listeningMode = memoState.impostazioni.listeningMode;
  if (listeningMode === "sleep" && Date.now() - memoSession.sleepStartedAt >= 10 * 60 * 1000) {
    memoStop(true); statoMemo("Sessione sonno completata"); return;
  }
  if (memoSession.indice >= memoSession.piano.length) {
    if (listeningMode === "loop" || listeningMode === "sleep") {
      memoSession.indice = 0;
      memoSession.stepRepeat = 0;
    }
    else { memoStop(false); statoMemo("Sessione completata"); return; }
  }
  const step = memoSession.piano[memoSession.indice];
  if (!step) { memoStop(false); statoMemo("Passo non valido"); return; }
  const coda = step.blockIndexes?.length ? step.blockIndexes : [unitaMostrata()];
  memoSession.currentStep = step;
  memoSession.waitingForUser = false;
  memoSession.feedbackVisible = false;
  memoSession.coda = coda;
  // Il player mostra dove sta leggendo, ma non tocca il punto di partenza:
  // altrimenti al primo passo (che copre tutta la porzione) la sessione
  // ripartirebbe sempre dall'ultima unità.
  // Su un passo lungo (testo completo, catena cumulativa) si recita dall'inizio,
  // quindi si evidenzia la prima unità; su un passo corto l'ultima è quella nuova.
  memoSession.unitaInCorso = coda.length > 2 ? coda[0] : coda[coda.length - 1];
  const token = ++memoSession.token;
  renderMemo();
  if (!step.audioActive) {
    if (step.requireUserAction) attendiRispostaMemo(token);
    else await completaPassoMemo(token);
    return;
  }
  statoMemo(`Preparazione audio · ${step.label || step.type}...`, true);
  try {
    const personaleCompatibile = MEMO_MODI_VOCE_PERSONALE.includes(memoState.impostazioni.contentMode);
    if (personaleCompatibile && memoState.impostazioni.sorgente === "personale" && await riproduciRegistrazioneMemo(coda, token)) return;
    await riproduciSintesiMemo(step, token);
  } catch (errore) {
    if (token !== memoSession.token) return;
    memoStop(false);
    statoMemo("Errore audio: " + errore.message);
  }
}

async function riproduciSintesiMemo(step, token) {
  const testo = String(step.audioText || step.content || "").replaceAll("||", " ").trim();
  if (!testo) {
    if (step.requireUserAction) attendiRispostaMemo(token);
    else await completaPassoMemo(token);
    return;
  }
  const rate = Math.round((Number(memoState.impostazioni.velocita) - 1) * 100);
  const query = new URLSearchParams({
    lingua: $("lingua").value, voce: $("voce").value,
    rate, pitch: m.pitch.get(), genere: m.genere.get(),
  });
  const risposta = await fetch("/genera?" + query, { method: "POST", body: testo });
  const tempi = await risposta.json();
  if (!risposta.ok) throw new Error("la voce non è stata generata");
  const audioRisposta = await fetch("/voce.mp3?t=" + Date.now());
  if (!audioRisposta.ok) throw new Error("file audio non disponibile");
  const blob = await audioRisposta.blob();
  if (token !== memoSession.token || !memoSession.playing) return;
  memoSession.parole = tempi;
  avviaAudioMemo(blob, token, null);
}

function avviaAudioMemo(blob, token, segmenti) {
  chiudiAudioMemo();
  const url = URL.createObjectURL(blob);
  const audio = new Audio(url);
  memoSession.objectUrl = url;
  memoSession.audio = audio;
  window.memoAudioAttivo = audio;
  audio.volume = Math.min(1, m.volume.get() / 100);
  if (segmenti) {
    memoSession.segmentIndex = 0;
    memoSession.segmentDone = false;
    if (audio.readyState >= 1) avviaSegmentoMemo(segmenti, token);
    else audio.onloadedmetadata = () => avviaSegmentoMemo(segmenti, token);
    audio.load();
    return;
  }
  audio.ontimeupdate = () => {
    const parola = memoSession.parole.find((item) => audio.currentTime >= item.inizio && audio.currentTime < item.fine);
    if (parola) evidenziaMemo(parola);
  };
  audio.onended = () => completaAudioPassoMemo(token);
  audio.onerror = () => { if (token === memoSession.token) { memoStop(false); statoMemo("Riproduzione audio non riuscita"); } };
  audio.play().then(() => statoMemo("In ascolto", true)).catch((errore) => {
    if (token !== memoSession.token) return;
    memoStop(false);
    statoMemo("Riproduzione bloccata: " + errore.message);
  });
}

function completaAudioPassoMemo(token) {
  if (token !== memoSession.token || !memoSession.playing) return;
  if (memoSession.currentStep?.requireUserAction) attendiRispostaMemo(token);
  else completaPassoMemo(token);
}

function avviaSegmentoMemo(segmenti, token) {
  const audio = memoSession.audio;
  if (!audio || token !== memoSession.token) return;
  if (memoSession.segmentIndex >= segmenti.length) { completaAudioPassoMemo(token); return; }
  const segmento = segmenti[memoSession.segmentIndex];
  memoSession.segmentDone = false;
  audio.currentTime = segmento.start;
  audio.ontimeupdate = () => {
    if (!memoSession.segmentDone && audio.currentTime >= segmento.end) {
      memoSession.segmentDone = true;
      audio.pause();
      memoSession.segmentIndex += 1;
      avviaSegmentoMemo(segmenti, token);
    }
  };
  audio.onended = () => {
    if (memoSession.segmentDone) return;
    memoSession.segmentDone = true;
    memoSession.segmentIndex += 1;
    avviaSegmentoMemo(segmenti, token);
  };
  audio.play().then(() => statoMemo("In ascolto · la mia voce", true)).catch(() => {
    memoStop(false); statoMemo("La registrazione non può essere riprodotta");
  });
}

function evidenziaMemo(parola) {
  if (memoSession.currentStep?.hideText || memoState.impostazioni.visualMode === "audio") return;
  const testo = String(memoSession.currentStep?.audioText || memoSession.currentStep?.content || "");
  $("memo-testo").innerHTML = escapeHtml(testo.slice(0, parola.da))
    + "<mark>" + escapeHtml(testo.slice(parola.da, parola.a)) + "</mark>"
    + escapeHtml(testo.slice(parola.a));
  $("memo-testo").querySelector("mark")?.scrollIntoView?.({ block: "nearest", behavior: "smooth" });
}

function attendiRispostaMemo(token) {
  if (token !== memoSession.token || !memoSession.playing) return;
  chiudiAudioMemo();
  memoSession.waitingForUser = true;
  const secondi = Math.max(0, Number(memoSession.currentStep?.pauseSeconds) || 0);
  const bottone = $("memo-continua");
  bottone.textContent = "Ho risposto · Mostra confronto";
  bottone.disabled = secondi > 0;
  renderMemo();
  if (!secondi) {
    statoMemo("Rispondi senza guardare, poi premi Continua", true);
    return;
  }
  statoMemo(`Tempo di risposta · almeno ${secondi} s`, true);
  clearTimeout(memoSession.timer);
  memoSession.timer = setTimeout(() => {
    if (token !== memoSession.token || !memoSession.waitingForUser) return;
    bottone.disabled = false;
    statoMemo("Ora confronta e continua", true);
  }, secondi * 1000);
}

async function continuaPassoMemo() {
  if (!memoSession.waitingForUser) return;
  const step = memoSession.currentStep;
  const deveMostrareConfronto = Boolean(step?.hideText || step?.metadata?.target);
  if (deveMostrareConfronto && !memoSession.feedbackVisible) {
    memoSession.feedbackVisible = true;
    $("memo-continua").textContent = "Continua";
    renderMemo();
    statoMemo("Confronta la risposta, poi continua", true);
    return;
  }
  clearTimeout(memoSession.timer);
  memoSession.waitingForUser = false;
  memoSession.feedbackVisible = false;
  $("memo-continua").disabled = false;
  await completaPassoMemo(memoSession.token);
}

async function completaPassoMemo(token) {
  if (token !== memoSession.token || !memoSession.playing) return;
  chiudiAudioMemo();
  for (const indice of memoSession.coda) {
    const unita = memoState.unita[indice];
    unita.ripetizioni = (unita.ripetizioni || 0) + 1;
    unita.padronanza = Math.min(100, (unita.padronanza || 0) + 5);
  }
  await salvaBinder();
  const repeats = Math.max(1, Number(memoSession.currentStep?.repetitions) || 1);
  memoSession.stepRepeat += 1;
  if (memoSession.stepRepeat >= repeats) {
    memoSession.indice += 1;
    memoSession.stepRepeat = 0;
  }
  const pausa = Number(memoState.impostazioni.pausa) * 1000;
  statoMemo(pausa ? "Pausa tra azioni..." : "Azione completata", true);
  renderMemo();
  memoSession.timer = setTimeout(riproduciPassoMemo, pausa);
}

function chiudiAudioMemo() {
  if (memoSession.audio) {
    memoSession.audio.pause();
    memoSession.audio.onloadedmetadata = null;
    memoSession.audio.ontimeupdate = null;
    memoSession.audio.onended = null;
    memoSession.audio.onerror = null;
  }
  if (memoSession.objectUrl) URL.revokeObjectURL(memoSession.objectUrl);
  memoSession.audio = null;
  window.memoAudioAttivo = null;
  memoSession.objectUrl = null;
}

function memoStop(azzera = true) {
  memoSession.token += 1;
  clearTimeout(memoSession.timer);
  chiudiAudioMemo();
  memoSession.playing = false;
  memoSession.paused = false;
  memoSession.waitingForUser = false;
  memoSession.feedbackVisible = false;
  memoSession.coda = [];
  memoSession.currentStep = null;
  memoSession.stepRepeat = 0;
  if (azzera) {
    memoSession.piano = [];
    memoSession.indice = 0;
    memoSession.unitaInCorso = null;
    memoSession.transizioni = {};
    aggiornaDebugMemo([]);
  }
  if (memoState) { renderMemo(); statoMemo("Pronto"); }
}

async function valutaMemo(valutazione) {
  if (!memoState) return;
  const unita = memoState.unita[unitaMostrata()];
  unita.ultimaValutazione = valutazione;
  unita.valutazioneSessione = valutazione;
  unita.padronanza = Math.max(0, Math.min(100, (unita.padronanza || 0) + (valutazione === "facile" ? 15 : valutazione === "medio" ? 7 : -5)));
  await salvaBinder();
  statoMemo("Valutazione salvata: " + valutazione);
  await registraTransizioneMemo(valutazione);
  renderMemo();
}

/* Transition training: il collegamento fallito viene riprovato da solo, senza
   ripartire dalla prima unità. Lo stato resta nella sessione: il ripasso nei
   giorni successivi è un modulo separato. */
async function registraTransizioneMemo(valutazione) {
  const step = memoSession.currentStep;
  if (!step || step.type !== "link" || step.blockIndexes?.length !== 2) return;
  const mode = memoState.impostazioni.contentMode;
  if (!MEMO_MODI_CON_RINFORZO.includes(mode)) return;
  const [precedente, corrente] = step.blockIndexes;
  const chiave = `${step.blocks[0]}->${step.blocks[1]}`;
  const stato = memoSession.transizioni[chiave] || "unknown";
  memoSession.transizioni[chiave] = valutazione === "difficile"
    ? "weak"
    : stato === "acceptable" || stato === "strong" ? "strong" : "acceptable";
  if (valutazione !== "difficile") return;
  const successivo = memoSession.piano[memoSession.indice + 1];
  if (successivo?.metadata?.transition === chiave) return;  // rinforzo già inserito
  const risposta = await fetch("/memo/rinforzo", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      mode,
      blocks: memoState.unita.map((unita) => unita.testo),
      previous: precedente,
      current: corrente,
      parameters: memoState.impostazioni.modeParameters[mode] || {},
    }),
  });
  const risultato = await risposta.json();
  if (!risposta.ok || !risultato.passi?.length) return;
  memoSession.piano.splice(memoSession.indice + 1, 0, ...risultato.passi);
  aggiornaDebugMemo(memoSession.piano);
  statoMemo(`Collegamento ${chiave} da rinforzare: lo ripetiamo subito`);
}

/* Registrazione personale, conservata nel database locale della webview. */
function apriMemoDB() {
  return new Promise((resolve, reject) => {
    const richiesta = indexedDB.open("memonote-recordings", 1);
    richiesta.onupgradeneeded = () => richiesta.result.createObjectStore("registrazioni");
    richiesta.onsuccess = () => resolve(richiesta.result);
    richiesta.onerror = () => reject(richiesta.error);
  });
}

/* Le registrazioni stanno nell'archivio su disco, accanto ai testi, così un
   backup della cartella porta via tutto. IndexedDB resta solo come sorgente da
   cui recuperare le registrazioni fatte con le versioni vecchie. */
async function salvaRegistrazioneMemo(id, blob) {
  const risposta = await fetch(`/registrazione?id=${encodeURIComponent(id)}`, {
    method: "POST", body: blob,
  });
  if (!risposta.ok) throw new Error((await risposta.json()).errore || "salvataggio rifiutato");
}

async function caricaRegistrazioneMemo(id) {
  const risposta = await fetch(`/registrazione?id=${encodeURIComponent(id)}`);
  if (risposta.ok) return await risposta.blob();
  const vecchia = await leggiRegistrazioneIndexedDB(id);
  if (!vecchia) return null;
  await salvaRegistrazioneMemo(id, vecchia);  // migrazione al primo uso
  return vecchia;
}

async function leggiRegistrazioneIndexedDB(id) {
  if (!("indexedDB" in window)) return null;
  try {
    const db = await apriMemoDB();
    const blob = await new Promise((resolve) => {
      const richiesta = db.transaction("registrazioni", "readonly").objectStore("registrazioni").get(id);
      richiesta.onsuccess = () => resolve(richiesta.result || null);
      richiesta.onerror = () => resolve(null);
    });
    db.close();
    return blob;
  } catch (errore) {
    return null;
  }
}

async function eliminaRegistrazioneMemo() {
  const item = documentoAttivo();
  if (!item) return;
  memoStop(true);
  await fetch(`/registrazione?id=${encodeURIComponent(item.id)}&azione=elimina`, { method: "POST" });
  memoState.unita.forEach((unita) => { unita.clip = null; });
  memoState.impostazioni.sorgente = "tts";
  await salvaBinder();
  $("memo-rec-stato").textContent = "Registrazione eliminata.";
  renderMemo();
}

async function mostraCartellaArchivio() {
  try {
    const dati = await (await fetch("/archivio")).json();
    $("memo-archivio").textContent = `Testi, progressi e registrazioni sono in: ${dati.cartella}`;
  } catch (errore) {
    $("memo-archivio").textContent = "Cartella dati non leggibile: " + errore.message;
  }
}

async function aggiornaStatoRegistrazione() {
  const item = documentoAttivo();
  if (!item || !memoState) return;
  try {
    // Solo un controllo di esistenza: l'audio non va scaricato per questo.
    const info = await (await fetch(`/registrazione?id=${encodeURIComponent(item.id)}&info=1`)).json();
    const esiste = info.esiste || Boolean(await leggiRegistrazioneIndexedDB(item.id));
    const clip = memoState.unita.filter((unita) => unita.clip).length;
    $("memo-elimina-rec").disabled = !esiste;
    if (esiste) $("memo-rec-stato").textContent = `${clip} segmenti vocali pronti su ${memoState.unita.length}.`;
  } catch (errore) {
    $("memo-rec-stato").textContent = "Archivio registrazioni non accessibile: " + errore.message;
  }
}

async function riproduciRegistrazioneMemo(coda, token) {
  const item = documentoAttivo();
  const segmenti = coda.map((indice) => memoState.unita[indice].clip).filter(Boolean);
  if (!item || segmenti.length !== coda.length) {
    memoState.impostazioni.sorgente = "tts";
    await salvaBinder();
    $("memo-rec-stato").textContent = "Registrazione incompleta: continuo con la voce di sintesi.";
    return false;
  }
  const blob = await caricaRegistrazioneMemo(item.id);
  if (!blob || token !== memoSession.token) return false;
  avviaAudioMemo(blob, token, segmenti);
  return true;
}

function trovaSilenziMemo(campioni, frequenza) {
  const finestra = Math.max(1, Math.round(frequenza * 0.02));
  const livelli = [];
  for (let i = 0; i < campioni.length; i += finestra) {
    let somma = 0; const fine = Math.min(campioni.length, i + finestra);
    for (let j = i; j < fine; j += 1) somma += campioni[j] * campioni[j];
    livelli.push(Math.sqrt(somma / Math.max(1, fine - i)));
  }
  const ordinati = [...livelli].sort((a, b) => b - a);
  const forte = ordinati[Math.floor(ordinati.length * 0.05)] || 0;
  const soglia = Math.max(0.01, forte * 0.15);
  const silenzi = []; let inizio = null;
  livelli.forEach((livello, indice) => {
    if (livello <= soglia && inizio === null) inizio = indice;
    if (livello > soglia && inizio !== null) { silenzi.push([inizio * 0.02, indice * 0.02]); inizio = null; }
  });
  if (inizio !== null) silenzi.push([inizio * 0.02, livelli.length * 0.02]);
  return silenzi.filter(([da, a]) => a - da >= 0.25);
}

async function segmentaRegistrazioneMemo(blob, numeroUnita) {
  const AudioContextCtor = window.AudioContext || window.webkitAudioContext;
  const contesto = new AudioContextCtor();
  const audioBuffer = await contesto.decodeAudioData(await blob.arrayBuffer());
  const durata = audioBuffer.duration;
  const silenzi = trovaSilenziMemo(audioBuffer.getChannelData(0), audioBuffer.sampleRate)
    .filter(([da, a]) => da > 0.1 && a < durata - 0.1)
    .map(([da, a]) => ({ punto: (da + a) / 2, durata: a - da }))
    .sort((a, b) => b.durata - a.durata)
    .slice(0, Math.max(0, numeroUnita - 1))
    .map((item) => item.punto);
  for (let i = 1; silenzi.length < numeroUnita - 1 && i < numeroUnita; i += 1) {
    const candidato = durata * i / numeroUnita;
    if (!silenzi.some((punto) => Math.abs(punto - candidato) < 0.15)) silenzi.push(candidato);
  }
  const limiti = [0, ...silenzi.sort((a, b) => a - b).slice(0, numeroUnita - 1), durata];
  await contesto.close();
  return Array.from({ length: Math.min(numeroUnita, limiti.length - 1) }, (_, indice) => ({ start: limiti[indice], end: limiti[indice + 1] }));
}

async function toggleRegistrazioneMemo() {
  if (!memoState) return;
  if (memoRecorder?.state === "recording") { memoRecorder.stop(); return; }
  try {
    memoStop(true);
    memoRecorderStream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true } });
    memoRecorderChunks = [];
    memoRecorder = new MediaRecorder(memoRecorderStream);
    memoRecorder.ondataavailable = (evento) => { if (evento.data.size) memoRecorderChunks.push(evento.data); };
    memoRecorder.onstop = async () => {
      clearInterval(memoRecordingTimer);
      memoRecorderStream?.getTracks().forEach((traccia) => traccia.stop());
      $("memo-registra").textContent = "● Registra la mia voce";
      $("memo-rec-stato").textContent = "Analisi delle pause...";
      try {
        const blob = new Blob(memoRecorderChunks, { type: memoRecorder.mimeType || "audio/webm" });
        const segmenti = await segmentaRegistrazioneMemo(blob, memoState.unita.length);
        memoState.unita.forEach((unita, indice) => { unita.clip = segmenti[indice] || null; });
        await salvaRegistrazioneMemo(documentoAttivo().id, blob);
        memoState.impostazioni.sorgente = "personale";
        await salvaBinder();
        renderMemo();
        $("memo-rec-stato").textContent = `${segmenti.length} segmenti creati. Ora ascolti la tua voce.`;
        $("memo-elimina-rec").disabled = false;
      } catch (errore) {
        $("memo-rec-stato").textContent = "Registrazione non elaborata: " + errore.message;
      }
    };
    memoRecorder.start(500);
    memoRecordingStartedAt = Date.now();
    $("memo-registra").textContent = "■ Ferma registrazione";
    memoRecordingTimer = setInterval(() => {
      const secondi = Math.floor((Date.now() - memoRecordingStartedAt) / 1000);
      $("memo-rec-stato").textContent = `Registrazione ${String(Math.floor(secondi / 60)).padStart(2, "0")}:${String(secondi % 60).padStart(2, "0")} · lascia una pausa tra le unità`;
    }, 500);
  } catch (errore) {
    $("memo-rec-stato").textContent = "Microfono non disponibile: " + errore.message;
  }
}

$("tb-scrivi").addEventListener("click", () => impostaModalitaApp("scrivi"));
$("tb-memo").addEventListener("click", () => impostaModalitaApp("memo"));
$("memo-play").addEventListener("click", memoPlayPause);
$("memo-stop").addEventListener("click", () => memoStop(true));
$("memo-restart").addEventListener("click", memoRestart);
$("memo-prev").addEventListener("click", async () => { if (memoState) await selezionaUnitaMemo(unitaMostrata() - 1); });
$("memo-next").addEventListener("click", async () => { if (memoState) await selezionaUnitaMemo(unitaMostrata() + 1); });
$("memo-modifica").addEventListener("click", toggleModificaMemo);
$("memo-testo-editor").addEventListener("input", (evento) => { memoBozzaTesto = evento.target.value; });
$("memo-testo-editor").addEventListener("keydown", async (evento) => {
  if ((evento.metaKey || evento.ctrlKey) && evento.key === "Enter") {
    evento.preventDefault();
    memoBozzaTesto = evento.target.value;
    await salvaTestoUnitaMemo("Testo salvato");
    focusEditorMemo(evento.target.selectionStart);
  }
});
$("memo-salva-testo").addEventListener("click", async () => {
  memoBozzaTesto = $("memo-testo-editor").value;
  const posizione = $("memo-testo-editor").selectionStart;
  await salvaTestoUnitaMemo("Testo salvato");
  focusEditorMemo(posizione);
});
$("memo-dividi").addEventListener("click", dividiUnitaAlCursore);
$("memo-unisci-prima").addEventListener("click", async () => await unisciUnitaMemo(-1));
$("memo-unisci-dopo").addEventListener("click", async () => await unisciUnitaMemo(1));
$("memo-sincronizza").addEventListener("click", async () => {
  memoStop(true);
  if (memoModificaAttiva) {
    await salvaTestoUnitaMemo("Modifiche salvate");
    memoModificaAttiva = false;
    memoBozzaIndice = null;
  }
  await preparaMemo(true);
  statoMemo("Testo sincronizzato");
});
$("memo-continua").addEventListener("click", continuaPassoMemo);
$("memo-da").addEventListener("change", async (e) => await selezionaUnitaMemo(Number(e.target.value) - 1));
$("memo-a").addEventListener("change", async (e) => await impostaFinePorzione(Number(e.target.value)));
$("memo-tutto").addEventListener("click", studiaTuttoIlTesto);
document.querySelectorAll("[data-learning-mode]").forEach((button) => {
  button.addEventListener("click", async () => await selezionaLearningMode(button.dataset.learningMode));
});
$("memo-ascolto").addEventListener("change", async (e) => { memoStop(true); await salvaMemoImpostazione("listeningMode", e.target.value); });
$("memo-visualizzazione").addEventListener("change", async (e) => await salvaMemoImpostazione("visualMode", e.target.value));
$("memo-taglio").addEventListener("change", async (e) => { await salvaMemoImpostazione("taglio", e.target.value); await preparaMemo(true); });
$("memo-velocita").addEventListener("input", async (e) => await salvaMemoImpostazione("velocita", Number(e.target.value)));
$("memo-pausa").addEventListener("input", async (e) => await salvaMemoImpostazione("pausa", Number(e.target.value)));
$("memo-sorgente").addEventListener("change", async (e) => await salvaMemoImpostazione("sorgente", e.target.value));

const PARAMETRI_NUMERICI = {
  "memo-poetry-new": "newBlockRepeats", "memo-poetry-link": "linkRepeats",
  "memo-poetry-cumulative": "cumulativeRepeats", "memo-poetry-full": "fullTextRepeats",
  "memo-quran-ayah": "ayahRepeats", "memo-quran-link": "linkRepeats",
  "memo-quran-cumulative": "cumulativeRepeats", "memo-text-new": "newBlockRepeats",
  "memo-text-link": "linkRepeats", "memo-text-cumulative": "cumulativeRepeats",
  "memo-text-full": "fullTextRepeats", "memo-scientific-pause": "recallPause",
  "memo-math-pause": "responsePause", "memo-language-audio": "audioRepeats",
  "memo-language-pause": "responsePause", "memo-custom-pause": "hideTextPause",
};
Object.entries(PARAMETRI_NUMERICI).forEach(([id, chiave]) => {
  $(id).addEventListener("change", async (e) => await salvaParametroModalita(chiave, Number(e.target.value)));
});

const PARAMETRI_BOOLEANI = {
  "memo-scientific-relations": "askRelationships", "memo-scientific-application": "includeApplication",
  "memo-math-predict": "predictNextStep", "memo-math-step": "showStepByStep",
  "memo-math-mixed": "includeMixedProblem", "memo-language-translation": "showTranslation",
  "memo-language-recall": "recallWithoutText", "memo-language-production": "includeProduction",
  "memo-language-transfer": "includeTransfer",
};
Object.entries(PARAMETRI_BOOLEANI).forEach(([id, chiave]) => {
  $(id).addEventListener("change", async (e) => await salvaParametroModalita(chiave, e.target.checked));
});
$("memo-quran-variant").addEventListener("change", async (e) => await salvaParametroModalita("variant", e.target.value));
$("memo-language-variant").addEventListener("change", async (e) => await salvaParametroModalita("variant", e.target.value));
$("memo-language-native").addEventListener("change", async (e) => await salvaParametroModalita("nativeLanguage", e.target.value.trim()));
$("memo-language-target").addEventListener("change", async (e) => await salvaParametroModalita("targetLanguage", e.target.value.trim()));
$("memo-custom-sequence").addEventListener("change", async (e) => await salvaParametroModalita("sequence", e.target.value.trim()));
$("memo-registra").addEventListener("click", toggleRegistrazioneMemo);
$("memo-elimina-rec").addEventListener("click", eliminaRegistrazioneMemo);
document.querySelectorAll("[data-memo-review]").forEach((bottone) => bottone.addEventListener("click", async () => await valutaMemo(bottone.dataset.memoReview)));

/* ===== DETTATURA ===== */
const LOCALE_DETTATURA = { it: "it-IT", fr: "fr-FR", es: "es-ES", en: "en-US", de: "de-DE", pt: "pt-PT", el: "el-GR", ru: "ru-RU", ar: "ar-SA" };
let registratoreAudio = null, flussoAudio = null, frammentiAudio = [], timerRec = null, inizioRec = 0;
let trascrizioneInCorso = false;

function statoRec(testo, tipo = "") {
  $("rec-stato").textContent = testo;
  $("rec-punto").className = "rec-punto" + (tipo ? " " + tipo : "");
}

function apriTrascrizione() {
  $("trascrizione-lingua").value = $("lingua").value;
  $("trascrizione-modal").hidden = false;
  statoRec("Pronto per registrare");
}

function chiudiTrascrizione() {
  if (registratoreAudio?.state === "recording") {
    statoRec("Ferma la registrazione prima di chiudere", "live");
    return;
  }
  if (trascrizioneInCorso) return;
  $("trascrizione-modal").hidden = true;
}

function mimeRegistrazione() {
  const candidati = ["audio/mp4", "audio/webm;codecs=opus", "audio/webm", "audio/ogg;codecs=opus"];
  return candidati.find((tipo) => MediaRecorder.isTypeSupported?.(tipo)) || "";
}

function estensioneAudio(nome, tipo) {
  const trovata = (nome || "").match(/\.([a-z0-9]+)$/i)?.[1];
  if (trovata) return trovata.toLowerCase();
  if (/mp4|m4a/.test(tipo)) return "m4a";
  if (/ogg/.test(tipo)) return "ogg";
  if (/wav/.test(tipo)) return "wav";
  if (/mpeg|mp3/.test(tipo)) return "mp3";
  return "webm";
}

async function avviaRegistrazione() {
  try {
    flussoAudio = await navigator.mediaDevices.getUserMedia({
      audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
    });
    frammentiAudio = [];
    const mimeType = mimeRegistrazione();
    registratoreAudio = new MediaRecorder(flussoAudio, mimeType ? { mimeType } : undefined);
    registratoreAudio.ondataavailable = (evento) => { if (evento.data.size) frammentiAudio.push(evento.data); };
    registratoreAudio.onstop = async () => {
      clearInterval(timerRec);
      flussoAudio?.getTracks().forEach((traccia) => traccia.stop());
      const blob = new Blob(frammentiAudio, { type: registratoreAudio.mimeType || "audio/webm" });
      await inviaAudioDaTrascrivere(blob, "registrazione." + estensioneAudio("", blob.type));
    };
    registratoreAudio.start(500);
    inizioRec = Date.now();
    $("rec-avvia").disabled = true;
    $("rec-ferma").disabled = false;
    $("rec-audio-file").disabled = true;
    statoRec("Registrazione 00:00", "live");
    timerRec = setInterval(() => {
      const secondi = Math.floor((Date.now() - inizioRec) / 1000);
      const minuti = String(Math.floor(secondi / 60)).padStart(2, "0");
      statoRec("Registrazione " + minuti + ":" + String(secondi % 60).padStart(2, "0"), "live");
    }, 500);
  } catch (errore) {
    statoRec("Microfono non disponibile: " + errore.message);
  }
}

function fermaRegistrazione() {
  if (registratoreAudio?.state === "recording") {
    $("rec-ferma").disabled = true;
    registratoreAudio.stop();
  }
}

async function inserisciTrascrizione(testo) {
  if (!attivoId) {
    const data = new Date().toLocaleString("it-IT", { dateStyle: "short", timeStyle: "short" });
    await creaDocumentoConTesto("Trascrizione " + data, "");
  }
  const campo = $("testo");
  const inizio = campo.selectionStart ?? campo.value.length;
  const fine = campo.selectionEnd ?? inizio;
  const prima = campo.value.slice(0, inizio);
  const separatore = prima && !/[\s\n]$/.test(prima) ? " " : "";
  const inserito = separatore + testo;
  campo.value = prima + inserito + campo.value.slice(fine);
  campo.setSelectionRange(inizio + inserito.length, inizio + inserito.length);
  salvaTestoAttivo();
  aggiornaConteggio();
  richiediAggiornamento();
}

async function inviaAudioDaTrascrivere(blob, nome) {
  if (!blob?.size) { statoRec("La registrazione è vuota"); return; }
  trascrizioneInCorso = true;
  $("rec-avvia").disabled = true;
  $("rec-ferma").disabled = true;
  $("rec-audio-file").disabled = true;
  $("rec-chiudi").disabled = true;
  statoRec("Trascrizione Whisper in corso...", "wait");
  try {
    const estensione = estensioneAudio(nome, blob.type);
    const query = new URLSearchParams({ lingua: $("trascrizione-lingua").value, estensione });
    const risposta = await fetch("/trascrivi?" + query, {
      method: "POST",
      headers: { "Content-Type": blob.type || "application/octet-stream" },
      body: blob,
    });
    const risultato = await risposta.json();
    if (!risposta.ok) throw new Error(risultato.errore || "trascrizione non riuscita");
    await inserisciTrascrizione(risultato.testo);
    statoRec("Trascrizione inserita · " + risultato.modello, "");
    stato("trascrizione inserita nel documento", "pronto");
  } catch (errore) {
    statoRec("Errore: " + errore.message);
    stato("errore di trascrizione", "errore");
  } finally {
    trascrizioneInCorso = false;
    $("rec-avvia").disabled = false;
    $("rec-audio-file").disabled = false;
    $("rec-chiudi").disabled = false;
  }
}

$("rec-avvia").addEventListener("click", avviaRegistrazione);
$("rec-ferma").addEventListener("click", fermaRegistrazione);
$("rec-audio-file").addEventListener("click", () => $("file-audio").click());
$("file-audio").addEventListener("change", async (evento) => {
  const file = evento.target.files?.[0];
  if (file) await inviaAudioDaTrascrivere(file, file.name);
  evento.target.value = "";
});
$("rec-chiudi").addEventListener("click", chiudiTrascrizione);
$("trascrizione-modal").addEventListener("click", (evento) => {
  if (evento.target === $("trascrizione-modal")) chiudiTrascrizione();
});
if (!window.MediaRecorder || !navigator.mediaDevices?.getUserMedia) {
  $("rec-avvia").disabled = true;
  $("rec-avvia").title = "Registrazione microfono non supportata; puoi comunque scegliere un file audio";
}

const RiconoscimentoVocale = window.SpeechRecognition || window.webkitSpeechRecognition;
let riconoscimento = null, dettando = false;

if (!RiconoscimentoVocale) {
  $("microfono").disabled = true;
  $("microfono").title = "Dettatura non supportata";
} else {
  $("microfono").addEventListener("click", () => {
    if (dettando) { riconoscimento.stop(); return; }
    riconoscimento = new RiconoscimentoVocale();
    riconoscimento.lang = LOCALE_DETTATURA[$("lingua").value] || "it-IT";
    riconoscimento.continuous = true;
    riconoscimento.interimResults = false;
    riconoscimento.onstart = () => { dettando = true; $("microfono").classList.add("attivo"); stato("in ascolto...", "attesa"); };
    riconoscimento.onresult = (e) => {
      let aggiunta = "";
      for (let i = e.resultIndex; i < e.results.length; i++) { if (e.results[i].isFinal) aggiunta += e.results[i][0].transcript; }
      aggiunta = aggiunta.trim();
      if (!aggiunta) return;
      const testoEl = $("testo");
      const serveSpazio = testoEl.value && !/\s$/.test(testoEl.value);
      testoEl.value += (serveSpazio ? " " : "") + aggiunta;
      salvaTestoAttivo();
      richiediAggiornamento();
    };
    riconoscimento.onerror = () => { dettando = false; $("microfono").classList.remove("attivo"); };
    riconoscimento.onend = () => { dettando = false; $("microfono").classList.remove("attivo"); };
    riconoscimento.start();
  });
}

/* ===== GENERAZIONE AUDIO ===== */
let generazioneAttuale = 0;

function impostaProgresso(percento) { $("barra-progresso-riempi").style.width = percento + "%"; }

function pollaProgresso(mioId) {
  return setInterval(async () => {
    if (mioId !== generazioneAttuale) return;
    try {
      const r = await fetch("/progresso");
      if (r.ok && mioId === generazioneAttuale) {
        const { percento } = await r.json();
        impostaProgresso(percento);
      }
    } catch (_) {
      // La finestra può chiudersi o cambiare modalità durante il polling.
    }
  }, 200);
}

async function generaAudio() {
  const testo = $("testo").value;
  if (!testo.trim()) return;
  const mioId = ++generazioneAttuale;
  stato("aggiornamento in corso...", "attesa");
  if (!playing) $("play").disabled = true;
  impostaProgresso(0);
  const timerProgresso = pollaProgresso(mioId);
  const parametri = new URLSearchParams({
    lingua: $("lingua").value, voce: $("voce").value,
    rate: m.rate.get(), pitch: m.pitch.get(), genere: m.genere.get(),
  });
  try {
    const resp = await fetch("/genera?" + parametri, { method: "POST", body: testo });
    if (mioId !== generazioneAttuale) return;
    if (!resp.ok) { stato("errore nella generazione", "errore"); return; }
    parole = await resp.json();
    if (mioId !== generazioneAttuale) return;
    paginaEvidenziata = -1;
    $("specchio").innerHTML = "";
    ctx = ctx || new (window.AudioContext || window.webkitAudioContext)();
    if (!gain) { gain = ctx.createGain(); gain.gain.value = m.volume.get() / 100; gain.connect(ctx.destination); }
    const rispostaAudio = await fetch("/voce.mp3?t=" + Date.now());
    if (!rispostaAudio.ok) throw new Error("audio non disponibile");
    const bytes = await rispostaAudio.arrayBuffer();
    if (mioId !== generazioneAttuale) return;
    buffer = await ctx.decodeAudioData(bytes);
    if (mioId !== generazioneAttuale) return;
    impostaProgresso(100);
    stato("pronto \u2014 voce naturale aggiornata", "pronto");
    if (!playing) $("play").disabled = false;
  } catch (errore) {
    if (mioId === generazioneAttuale) stato("voce non disponibile: " + errore.message, "errore");
  } finally {
    clearInterval(timerProgresso);
  }
}

function richiediAggiornamento() { clearTimeout(timerAggiornamento); timerAggiornamento = setTimeout(generaAudio, 1200); }
function generaSubito() { clearTimeout(timerAggiornamento); generaAudio(); }

$("testo").addEventListener("input", () => { salvaTestoAttivo(); richiediAggiornamento(); });
$("lingua").addEventListener("change", () => { popolaVoci(filtroGenere); generaSubito(); });

$("play").onclick = () => { if (playing) ferma(); else avvia(pausedAt); aggiornaBottonePlay(); };

function salvaTestoAttivo() {
  if (!attivoId) return;
  const item = trovaNodo(binder.items, attivoId);
  if (item) item.testo = $("testo").value;
  clearTimeout(window._timerSalvaBinder);
  window._timerSalvaBinder = setTimeout(salvaBinder, 500);
}

function cerca(daCapo) {
  const termine = $("ricerca").value;
  if (!termine) return;
  const testoEl = $("testo");
  const testo = testoEl.value.toLowerCase();
  const daPos = daCapo ? 0 : testoEl.selectionEnd || 0;
  let idx = testo.indexOf(termine.toLowerCase(), daPos);
  if (idx === -1) idx = testo.indexOf(termine.toLowerCase(), 0);
  if (idx === -1) { stato('nessun risultato per "' + termine + '"', "errore"); return; }
  testoEl.focus();
  testoEl.setSelectionRange(idx, idx + termine.length);
  stato("trovato", "pronto");
}
$("ricerca").addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); cerca(false); } });
$("ricerca-avanti").addEventListener("click", () => cerca(false));

/* ===== AVVIO ===== */
caricaBinder()
  .then(() => {
    if (localStorage.getItem("memonote.modalita") === "memo") return impostaModalitaApp("memo");
  })
  .catch((errore) => stato("errore nel caricamento documenti: " + errore.message, "errore"));
caricaVoci().catch(() => stato("errore nel caricamento delle voci", "errore"));
</script>
</body></html>"""


class Handler(BaseHTTPRequestHandler):
    def _serve_file(self, path, tipo="audio/mpeg"):
        self.send_response(200)
        self.send_header("Content-Type", tipo)
        self.end_headers()
        with open(path, "rb") as f:
            self.wfile.write(f.read())

    def _scrivi_json(self, dati, stato_http=200):
        corpo = json.dumps(dati, ensure_ascii=False).encode()
        self.send_response(stato_http)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(corpo)))
        self.end_headers()
        self.wfile.write(corpo)

    def _leggi_bytes(self, limite=None):
        length = max(0, int(self.headers.get("Content-Length", 0)))
        if limite is not None and length > limite:
            raise ValueError(f"File troppo grande: massimo {limite // (1024 * 1024)} MB")
        return self.rfile.read(length) if length else b""

    def _leggi_body(self):
        return self._leggi_bytes().decode() if self.headers.get("Content-Length") else ""


    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/voce.mp3" and os.path.exists(VOCE_MP3):
            return self._serve_file(VOCE_MP3)
        if path == "/progresso":
            percento = min(100, round(PROGRESSO["fatto"] / PROGRESSO["totale"] * 100))
            return self._scrivi_json({"percento": percento})
        if path == "/binder":
            return self._scrivi_json(leggi_binder())
        if path == "/archivio":
            return self._scrivi_json({
                "cartella": str(ARCHIVIO_DIR),
                "confermato": archivio_confermato(),
            })
        if path == "/registrazione":
            parametri = parse_qs(self.path.partition("?")[2])
            file_audio = percorso_registrazione(parametri.get("id", [""])[0])
            esiste = bool(file_audio and file_audio.exists())
            # Sapere se una registrazione c'è non deve costare il suo scaricamento.
            if parametri.get("info", [""])[0] == "1":
                return self._scrivi_json({
                    "esiste": esiste,
                    "bytes": file_audio.stat().st_size if esiste else 0,
                })
            if not esiste:
                return self._scrivi_json({"errore": "registrazione assente"}, 404)
            return self._serve_file(file_audio, "audio/webm")
        if path == "/voci":
            return self._scrivi_json(VOCI)
        if path == "/memo/modalita":
            return self._scrivi_json({"modalita": available_modes()})
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(PAGE.encode())

    def do_POST(self):
        if origine_estranea(self):
            return self._scrivi_json({"errore": "origine non consentita"}, 403)
        path = self.path.partition("?")[0]
        parametri = parse_qs(self.path.partition("?")[2])
        if path == "/memo/piano":
            try:
                payload = json.loads(self._leggi_body() or "{}")
                piano = build_learning_plan(
                    payload.get("mode", "text"),
                    payload.get("blocks", []),
                    payload.get("start", 0),
                    payload.get("parameters", {}),
                    end=payload.get("end"),
                )
                LOGGER.info(
                    "sequenza_apprendimento_generata",
                    extra={"percorso": payload.get("mode", "text")},
                )
                return self._scrivi_json({"piano": piano})
            except (ValueError, TypeError, json.JSONDecodeError) as errore:
                return self._scrivi_json({"errore": str(errore)}, 400)
        if path == "/memo/rinforzo":
            try:
                payload = json.loads(self._leggi_body() or "{}")
                passi = build_reinforcement(
                    payload.get("mode", "text"),
                    payload.get("blocks", []),
                    payload.get("previous", 0),
                    payload.get("current", 0),
                    payload.get("parameters", {}),
                )
                return self._scrivi_json({"passi": passi})
            except (ValueError, TypeError, json.JSONDecodeError) as errore:
                return self._scrivi_json({"errore": str(errore)}, 400)
        if path == "/memo/prepara":
            try:
                modalita_taglio = parametri.get("taglio", ["auto"])[0]
                tipo = parametri.get("tipo", [None])[0]
                if tipo:
                    unita = segment_content(
                        tipo,
                        self._leggi_body(),
                        custom=modalita_taglio == "personalizzata",
                    )
                    return self._scrivi_json({"unita": unita})
                modalita = parametri.get("modalita", ["cumulativa"])[0]
                ripetizioni = int(parametri.get("ripetizioni", ["4"])[0])
                corrente = int(parametri.get("corrente", ["0"])[0])
                unita = dividi_unita_memorepetition(
                    self._leggi_body(),
                    personalizzata=modalita_taglio == "personalizzata",
                )
                piano = crea_piano_memorepetition(
                    len(unita), modalita, ripetizioni, corrente,
                )
                return self._scrivi_json({"unita": unita, "piano": piano})
            except (ValueError, TypeError) as errore:
                return self._scrivi_json({"errore": str(errore)}, 400)
        if path == "/registrazione":
            try:
                file_audio = percorso_registrazione(parametri.get("id", [""])[0])
                if not file_audio:
                    return self._scrivi_json({"errore": "documento non valido"}, 400)
                if parametri.get("azione", [""])[0] == "elimina":
                    file_audio.unlink(missing_ok=True)
                    return self._scrivi_json({"eliminata": True})
                dati = self._leggi_bytes(MAX_AUDIO_BYTES)
                if not dati:
                    return self._scrivi_json({"errore": "audio vuoto"}, 400)
                file_audio.parent.mkdir(parents=True, exist_ok=True)
                file_audio.write_bytes(dati)
                return self._scrivi_json({"salvata": True, "bytes": len(dati)})
            except (ValueError, OSError) as errore:
                return self._scrivi_json({"errore": str(errore)}, 400)
        if path == "/importa":
            try:
                nome = parametri.get("nome", ["Documento.txt"])[0]
                risultato = estrai_testo_documento(nome, self._leggi_bytes(MAX_DOCUMENTO_BYTES))
                LOGGER.info("documento_importato")
                return self._scrivi_json(risultato)
            except (ValueError, KeyError, OSError, zipfile.BadZipFile) as errore:
                LOGGER.warning("importazione_documento_fallita")
                return self._scrivi_json({"errore": str(errore)}, 400)
            except Exception as errore:
                LOGGER.exception("importazione_documento_errore")
                return self._scrivi_json({"errore": f"Impossibile leggere il documento: {errore}"}, 500)
        if path == "/trascrivi":
            try:
                lingua = parametri.get("lingua", ["it"])[0]
                estensione = parametri.get("estensione", ["webm"])[0]
                audio = self._leggi_bytes(MAX_AUDIO_BYTES)
                if not audio:
                    raise ValueError("La registrazione è vuota")
                risultato = asyncio.run(trascrivi_audio(audio, estensione, lingua))
                return self._scrivi_json(risultato)
            except ValueError as errore:
                return self._scrivi_json({"errore": str(errore)}, 400)
            except RuntimeError as errore:
                LOGGER.warning("trascrizione_fallita")
                return self._scrivi_json({"errore": str(errore)}, 503)
            except Exception as errore:
                LOGGER.exception("trascrizione_errore")
                return self._scrivi_json({"errore": f"Trascrizione non riuscita: {errore}"}, 500)
        if path == "/binder":
            binder = json.loads(self._leggi_body())
            scrivi_binder(binder)
            return self._scrivi_json({"ok": True})
        if path == "/genera":
            try:
                lingua = parametri.get("lingua", ["it"])[0]
                genere = int(parametri.get("genere", ["50"])[0])
                rate_val = int(parametri.get("rate", ["0"])[0])
                pitch_val = int(parametri.get("pitch", ["0"])[0])
                voce = scegli_voce(lingua, parametri.get("voce", [""])[0], genere)
                pitch_genere = -(50 - genere) if genere < 50 else genere - 50
                rate = f"{rate_val:+d}%"
                pitch = f"{pitch_val + pitch_genere:+d}Hz"
                testo_originale = self._leggi_body()
                testo_pulito = SIMBOLI_NON_LEGGIBILI.sub(" ", testo_originale)
                parole = []
                if testo_pulito.strip():
                    parole = asyncio.run(genera_con_tempi(testo_pulito, voce, VOCE_MP3, rate, pitch))
                    parole = mappa_posizioni(testo_originale, parole)
                LOGGER.info("audio_generato", extra={"voce": voce, "lingua": lingua})
                return self._scrivi_json(parole)
            except (ValueError, RuntimeError, OSError) as errore:
                LOGGER.warning("generazione_audio_fallita")
                return self._scrivi_json({"errore": str(errore)}, 503)
            except Exception as errore:
                LOGGER.exception("generazione_audio_errore")
                return self._scrivi_json({"errore": f"Audio non generato: {errore}"}, 500)
        self.send_response(404)
        self.end_headers()

    def log_message(self, format, *args):
        LOGGER.info("richiesta_http", extra={"richiesta": format % args})


class ServerLocale(ThreadingHTTPServer):
    daemon_threads = True


def chiedi_cartella_archivio(finestra):
    """Al primo avvio l'utente decide dove tenere i suoi dati.

    Su macOS il permesso di accesso non si chiede a mano: lo chiede il sistema
    quando l'app tocca Documenti o Scrivania, cioè subito dopo questa scelta.
    """
    import webview

    if archivio_confermato():
        usa_archivio(archivio_scelto(), ricorda=False)
        return
    try:
        scelta = finestra.create_file_dialog(
            webview.FileDialog.FOLDER,
            directory=str(Path.home() / "Documents"),
        )
    except Exception:
        LOGGER.exception("dialogo_cartella_fallito")
        scelta = None
    if scelta:
        cartella = Path(scelta[0])
        # Chi sceglie "Documenti" vuole i dati in una sottocartella, non sparsi.
        if cartella.name != APP_NAME:
            cartella = cartella / APP_NAME
    else:
        cartella = ARCHIVIO_PREDEFINITO
    usa_archivio(cartella)
    LOGGER.info("archivio_scelto", extra={"percorso": str(cartella)})
    finestra.evaluate_js("location.reload()")


def _chiusura_da_segnale(numero, _frame):
    """Distingue «l'utente ha chiuso la finestra» da «qualcuno ha ucciso il processo».

    Senza questo, nel log restava solo `app_chiusa` e le due cose erano
    indistinguibili.
    """
    LOGGER.warning("segnale_ricevuto", extra={"percorso": signal.Signals(numero).name})
    raise SystemExit(0)


def avvia_app_desktop():
    """Avvia il backend locale e lo mostra dentro una finestra desktop nativa."""
    import webview

    for numero in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(numero, _chiusura_da_segnale)

    server = ServerLocale((HOST_LOCALE, PORTA_LOCALE), Handler)
    if HOST_LOCALE not in ("127.0.0.1", "localhost"):
        LOGGER.warning("server_esposto_in_rete", extra={"percorso": HOST_LOCALE})
    porta = server.server_address[1]
    thread_server = Thread(
        target=server.serve_forever,
        name="memonote-server",
        daemon=True,
    )
    thread_server.start()

    storage_webview = DATA_DIR / "webview"
    storage_webview.mkdir(parents=True, exist_ok=True)
    LOGGER.info("app_avviata")
    finestra = webview.create_window(
        APP_NAME,
        f"http://127.0.0.1:{porta}/",
        width=1440,
        height=900,
        min_size=(900, 600),
        background_color="#1e1e1e",
        text_select=True,
        zoomable=True,
    )
    try:
        webview.start(
            chiedi_cartella_archivio,
            finestra,
            debug=False,
            private_mode=False,
            storage_path=str(storage_webview),
        )
    finally:
        server.shutdown()
        server.server_close()
        thread_server.join(timeout=2)
        LOGGER.info("app_chiusa")


if __name__ == "__main__":
    try:
        avvia_app_desktop()
    except Exception:
        LOGGER.exception("avvio_fallito")
        raise
