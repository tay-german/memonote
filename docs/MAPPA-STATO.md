# Mappa dello stato reale di MemoNote

Rilevata leggendo il codice il **07/08/2026**, non a memoria. Ogni riga «c'è» è
stata verificata nel sorgente o eseguita contro l'app in funzione. Serve a non
riscrivere quello che già gira.

Riferimento: la lista di requisiti del «Sistema di Memorizzazione Intelligente»
e la specifica `~/PROMPT-MOTORE-APPRENDIMENTO.md`.

---

## 1. Dove finiscono i testi

Tre posti diversi, tutti locali. Niente cloud, niente account.

### 1.1 Testi e stato di memorizzazione → `binder.json`

```
~/Library/Application Support/MemoNote/binder.json
```

Un unico file JSON, oggi **54 KB**. Contiene l'albero del Binder: cartelle,
documenti, testo di ogni documento e — per i documenti già portati in
MemoRepetition — lo stato della memorizzazione.

Struttura di un documento:

```json
{
  "id": "dde25d0c",
  "tipo": "documento",
  "nome": "Sinossi",
  "testo": "…testo intero, sorgente unica…",
  "memo": {
    "testoSorgente": "…",
    "corrente": 12,
    "unita": [
      {
        "testo": "…",
        "ripetizioni": 4,
        "padronanza": 35,
        "ultimaValutazione": "medio",
        "clip": null,
        "livello": 0,
        "prossimaRevisione": 0
      }
    ],
    "impostazioni": { "contentMode": "text", "velocita": 1.2, "modeParameters": { … } }
  }
}
```

Punti che contano:

- **Il testo del documento è la sorgente unica.** Le unità derivano dal testo;
  modificarne una riscrive anche il documento nell'editor. Non ci sono due copie
  che possono divergere.
- Lo stato di memorizzazione vive **dentro il documento**, non in un database a
  parte. Esportare un documento porta con sé i progressi.
- Le impostazioni di ogni motore (`modeParameters`) sono salvate per documento:
  due testi diversi possono avere configurazioni diverse.
- **`livello` e `prossimaRevisione` sono campi morti**: presenti nei dati,
  ricopiati da uno stato precedente (`app.py:1823-1824`), mai letti né scritti
  da nessuna logica. Sono lo scheletro lasciato lì per uno scheduler che non
  esiste. Vanno riusati o rimossi, non ignorati.
- Scrittura atomica: `scrivi_binder` passa da un file temporaneo (`app.py:205`).
  Un crash a metà salvataggio non corrompe il binder.
- Al primo avvio, se non c'è un binder, ne copia uno da `../Scrivener/binder.json`
  senza modificare l'originale.

Percorsi sovrascrivibili con `MEMONOTE_DATA_DIR`, `MEMONOTE_CACHE_DIR`,
`MEMONOTE_LOG_DIR` — è così che i test girano senza toccare i dati veri.

### 1.2 Registrazioni della propria voce → IndexedDB

```
IndexedDB "memonote-recordings", store "registrazioni"
```

Dentro la webview (`app.py:2585`). Sono blob audio, tenuti fuori dal binder per
non gonfiare il JSON. **Non seguono il documento**: se esporti il binder o
reinstalli, le registrazioni restano indietro.

### 1.3 Audio sintetizzato → cache

```
~/Library/Caches/MemoNote/voce.mp3
```

Un solo file, rigenerato a ogni frase. Non è memoria: è un buffer. La cache
Whisper vive nella stessa cartella.

### 1.4 Cosa NON viene salvato

Muore alla chiusura della sessione:

- il piano di apprendimento generato (`memoSession.piano`) — si rigenera;
- lo stato delle transizioni deboli (`memoSession.transizioni`) — **per scelta**,
  la persistenza appartiene al modulo di ripasso;
- tempo di risposta, esitazioni, tentativi: non vengono mai misurati.

---

## 2. Quello che c'è già

Verificato nel sorgente. Non va riscritto.

| Requisito | Dove | Nota |
|---|---|---|
| Import automatico documenti | `estrai_testo_documento` `app.py:446` | PDF, TXT, MD, CSV, JSON, XML, HTML, DOCX, DOC, RTF, ODT, EPUB. PDF solo-immagine richiede OCR a monte |
| Nessuna flashcard da creare | tutta l'architettura | Importi, scegli il modo, parte. Non esiste il concetto di scheda |
| Segmentazione per struttura, non per parole | `learning_modes/base.py` | `semantic_sentences` taglia solo a fine frase o paragrafo; versi per riga; ayah per marcatore `۝` esplicito |
| Algoritmo dedicato per categoria | `learning_modes/*.py` | 7 motori indipendenti: poesia, corano, testo, scientifico, matematica, lingua, personalizzato |
| Active recall prima di mostrare | `LearningStep.hide_text` + `require_user_action` | Testo nascosto, pausa, poi confronto |
| Sequenze non lineari | tutte le strategie | `A, B, AB, C, BC, ABC, D, CD, ABCD` |
| Collegamento fine blocco → inizio successivo | passi `link` / rabt | È il cuore delle modalità verbatim |
| Blocco debole ripetuto da solo | `transitions.py` | «Difficile» su un collegamento inserisce `B, C, B+C` senza ripartire da A |
| Punteggio per unità | `padronanza`, `ultimaValutazione` | Sale con le ripetizioni, scende su «Difficile» |
| Modalità di ascolto | `listeningMode`, `visualMode` | Normale, loop, sonno · audio+testo, solo audio |
| Velocità voce | `impostazioni.velocita` | 0.65× – 1.25×, globale |
| Registrazione e riproduzione della propria voce | IndexedDB + player | Divisione sulle pause |
| Dettatura e trascrizione locale | Whisper + `/trascrivi` | Nessuna API esterna |
| Vista debug della sequenza | `?debug=1` | Mostra i passi reali prima di eseguirli |
| Test | `tests/` | 52 unit test + verifica end-to-end nel browser |

---

## 3. Quello che manca davvero

Misurato: le voci sotto hanno **zero righe** di implementazione, salvo dove detto.

### 3.1 Scheduler — quando ripassare

**Zero righe.** Nessun `fsrs`, `sm2`, `scheduler`, nessuna data di ripasso viva.
I campi `livello` e `prossimaRevisione` esistono nei dati e non sono collegati a
niente.

Conseguenza concreta: finita la sessione, il giorno dopo l'app non sa dirti cosa
riprendere. È il buco più grande.

### 3.2 Riconoscimento automatico del tipo di testo

**Zero righe.** Il tipo lo scegli tu con i sette pulsanti. Il «principio
fondamentale» della richiesta — importi e basta — oggi non è vero: c'è una
scelta manuale in mezzo.

I motori dietro esistono già tutti. Manca solo il classificatore che li seleziona.

### 3.3 Velocità diversa per passo

**Zero righe, e nemmeno il campo.** `LearningStep` (`learning_modes/models.py`)
non ha `playback_speed`: la velocità è solo `impostazioni.velocita`, globale per
documento. Va aggiunto il campo al modello e poi letto dal player.

### 3.4 Misura di tempo di risposta ed esitazione

**Zero righe.** Oggi l'unico segnale è Facile / Medio / Difficile premuto a mano.
Senza tempi non si può alimentare nessun punteggio di difficoltà automatico né
uno scheduler serio.

**Ma il pezzo difficile è già in casa:** `SpeechRecognition` è attivo
nell'app per la dettatura (`app.py:2974`). Collegarlo agli step `recall` dà, in
un colpo, la verifica del richiamo e i tempi. Non va costruito da zero.

### 3.5 Statistiche di ritenzione

**Zero righe.** Oggi si contano ripetizioni e unità avviate. Niente memoria
stimata, niente probabilità di dimenticanza, niente blocchi fragili o critici.
Dipende da 3.1 e 3.4: senza scheduler e senza tempi, non c'è nulla da cui
stimare.

### 3.6 Modalità teatro

**Zero righe.** Nessun concetto di personaggio, battuta, scena o cambio scena.
È l'unica categoria della richiesta senza alcun motore.

### 3.7 Adattamento automatico

**Zero righe.** Lunghezza dei blocchi, ordine delle sequenze, frequenza: tutto
fisso o deciso a mano. Il rinforzo delle transizioni deboli è l'unico
adattamento presente, e reagisce a un giudizio manuale.

### 3.8 Bibbia e testi giuridici

Nessun motore dedicato. Funzionano oggi con «Testo / Discorso», che segmenta per
frase. Manca il riconoscimento delle strutture proprie (capitolo:versetto,
articolo/comma), che è soprattutto un problema di **segmentazione**, non di
sequenza.

---

## 4. Ordine consigliato

Uno per volta, ognuno verificabile da solo.

1. **Tempi + verifica del richiamo** collegando `SpeechRecognition` agli step
   `recall`. È il prerequisito di tutto il resto ed è quasi tutto già scritto.
   Sblocca anche il punto rimasto aperto nella specifica del motore.
2. **Scheduler** con FSRS come libreria, riusando `livello` e
   `prossimaRevisione` invece di aggiungere campi. FSRS decide *quando*, non
   *come si divide il testo*.
3. **Statistiche**, che a quel punto sono una lettura dei dati dei punti 1 e 2.
4. **Riconoscimento automatico del tipo di testo**, con la scelta manuale che
   resta come correzione.
5. **Velocità per passo**: collegare il campo che esiste già.
6. **Teatro** e **segmentazione per Bibbia / testi giuridici**.

---

## 5. Avvertenze da tenere in vista

- **«Superiore ad Anki e SuperMemo» non è progettabile, è misurabile.** Finché
  non è definito su cosa e contro cosa si misura, la frase non va scritta né nel
  codice né nell'interfaccia.
- **«Percentuale di memoria» e «probabilità di dimenticanza»** sono output di un
  modello, non misure di ciò che l'utente ricorda davvero. Vanno etichettate
  come stime, altrimenti la cifra pesa più di quanto valga.
- **La progressione di velocità 70/85/100/110/100/85** non ha, ad oggi, nessuna
  fonte a supporto. Può stare nell'app come opzione; non come «metodo
  scientifico».
- Le regole già fissate in `docs/learning-methods-sources.md` restano valide:
  nessuna sequenza è dichiarata «migliore», i conteggi sono sempre
  configurabili.
