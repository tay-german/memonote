/* MemoNote mobile: gira tutto sul telefono, senza server.
   La voce è quella del sistema (speechSynthesis), i dati stanno in localStorage. */

import {
  costruisciPiano, segmenta, rinforza, chiaveTransizione, aggiornaStato,
  modalitaDisponibili, MODI_CON_RINFORZO,
} from "./learning-modes.js";

const $ = (id) => document.getElementById(id);
const CHIAVE_SALVATAGGIO = "memonote.mobile.v1";

const ICONE = {
  poetry: "📝", quran: "☪️", text: "📖", scientific: "🔬",
  mathematics: "➗", language: "🌍", custom: "⚙️",
};
const DESCRIZIONI = {
  poetry: "Impara progressivamente versi e collegamenti.",
  quran: "Memorizza ayah e transizioni con metodo Hifz.",
  text: "Memorizza un testo mantenendo il filo del discorso.",
  scientific: "Comprendi, richiama e collega i concetti.",
  mathematics: "Passa dagli esempi guidati alla soluzione autonoma.",
  language: "Ascolta, ripeti, richiama e produci.",
  custom: "Scrivi tu la sequenza, per esempio: A×3 B×3 AB×2.",
};

const stato = {
  testo: "",
  unita: [],
  modo: "text",
  parametri: {},
  partenza: 0,
  fine: null,
  transizioni: {},
  lingua: "it",
  voce: "",
};

const sessione = {
  piano: [], indice: 0, ripetizione: 0, inCorso: null,
  attiva: false, inAttesa: false, mostraRisposta: false, timer: null,
};

/* === persistenza locale === */

function salva() {
  try {
    localStorage.setItem(CHIAVE_SALVATAGGIO, JSON.stringify({
      testo: stato.testo, modo: stato.modo, parametri: stato.parametri,
      partenza: stato.partenza, fine: stato.fine,
      lingua: stato.lingua, voce: stato.voce,
    }));
    $("salvataggio").textContent = "salvato sul dispositivo";
  } catch {
    $("salvataggio").textContent = "spazio esaurito: il testo non è stato salvato";
  }
}

function carica() {
  try {
    const salvato = JSON.parse(localStorage.getItem(CHIAVE_SALVATAGGIO) || "{}");
    stato.testo = salvato.testo ?? "";
    stato.modo = salvato.modo ?? "text";
    stato.parametri = salvato.parametri ?? {};
    stato.partenza = salvato.partenza ?? 0;
    stato.fine = salvato.fine ?? null;
    stato.lingua = salvato.lingua ?? (navigator.language || "it").slice(0, 2);
    stato.voce = salvato.voce ?? "";
  } catch { /* prima apertura o dati illeggibili: si riparte da zero */ }
}

/* === voce del sistema === */

// Le lingue scritte da destra a sinistra vanno mostrate così, non solo lette.
const LINGUE_RTL = new Set(["ar", "he", "fa", "ur"]);

let vociDisponibili = [];

function vociDellaLingua(lingua) {
  return vociDisponibili.filter((v) => v.lang.toLowerCase().startsWith(lingua));
}

function aggiornaElencoVoci() {
  vociDisponibili = speechSynthesis.getVoices();
  const disponibili = vociDellaLingua(stato.lingua);
  const scelta = $("voce");
  scelta.innerHTML = disponibili.length
    ? disponibili.map((v) => `<option value="${v.voiceURI}">${v.name}</option>`).join("")
    : '<option value="">nessuna voce installata</option>';
  if (disponibili.some((v) => v.voiceURI === stato.voce)) scelta.value = stato.voce;
  else stato.voce = disponibili[0]?.voiceURI ?? "";
  scelta.disabled = !disponibili.length;
  $("voce-nota").textContent = disponibili.length
    ? `${disponibili.length} voci disponibili su questo dispositivo.`
    : "Questo dispositivo non ha voci per questa lingua: aggiungile nelle impostazioni di sistema, "
      + "il testo resta comunque leggibile.";
  applicaDirezione();
}

function applicaDirezione() {
  const direzione = LINGUE_RTL.has(stato.lingua) ? "rtl" : "ltr";
  $("testo").setAttribute("dir", direzione);
  $("testo-passo").setAttribute("dir", direzione);
  $("testo").lang = stato.lingua;
  $("testo-passo").lang = stato.lingua;
}

speechSynthesis.addEventListener("voiceschanged", aggiornaElencoVoci);

function pronuncia(testo) {
  return new Promise((risolvi) => {
    if (!("speechSynthesis" in window) || !testo.trim()) return risolvi(false);
    speechSynthesis.cancel();
    const frase = new SpeechSynthesisUtterance(testo);
    const voce = vociDisponibili.find((v) => v.voiceURI === stato.voce)
      || vociDellaLingua(stato.lingua)[0];
    if (voce) { frase.voice = voce; frase.lang = voce.lang; }
    else frase.lang = stato.lingua;
    frase.rate = Number(stato.parametri.velocita ?? 0.9);
    frase.onend = () => risolvi(true);
    frase.onerror = () => risolvi(false);
    speechSynthesis.speak(frase);
  });
}

/* === porzione === */

function porzione() {
  const totale = stato.unita.length;
  if (!totale) return { da: 0, a: 0, totale: 0 };
  const da = Math.min(Math.max(0, stato.partenza), totale - 1);
  const fine = Number.isInteger(stato.fine) ? Math.min(stato.fine, totale - 1) : totale - 1;
  return { da, a: Math.max(da, fine), totale };
}

const unitaMostrata = () =>
  (Number.isInteger(sessione.inCorso) ? sessione.inCorso : porzione().da);

/* === interfaccia === */

function disegnaModi() {
  $("modi").innerHTML = modalitaDisponibili().map((m) => `
    <button class="modo" type="button" data-modo="${m.key}" aria-pressed="${m.key === stato.modo}">
      <span aria-hidden="true">${ICONE[m.key]}</span>${m.label}
    </button>`).join("");
  $("modi").querySelectorAll("[data-modo]").forEach((b) => {
    b.onclick = () => {
      stato.modo = b.dataset.modo;
      sessione.piano = [];
      if (stato.modo === "custom" && !stato.parametri.sequence) {
        stato.parametri = { ...stato.parametri, sequence: "A B AB" };
      }
      dividi();
      salva();
    };
  });
  $("modo-nota").textContent = DESCRIZIONI[stato.modo] ?? "";
}

function disegna() {
  const p = porzione();
  $("conteggio").textContent = stato.unita.length ? `${stato.unita.length} unità` : "";
  $("sezione-sessione").hidden = !stato.unita.length;
  $("modi").querySelectorAll("[data-modo]").forEach((b) => {
    b.setAttribute("aria-pressed", String(b.dataset.modo === stato.modo));
  });
  $("modo-nota").textContent = DESCRIZIONI[stato.modo] ?? "";
  if (!stato.unita.length) return;

  for (const [id, valore] of [["da", p.da + 1], ["a", p.a + 1]]) {
    const campo = $(id);
    campo.max = p.totale;
    if (document.activeElement !== campo) campo.value = valore;
  }
  const scelte = p.a - p.da + 1;
  $("porzione-nota").textContent =
    scelte === p.totale ? `tutte le ${p.totale}` : `${scelte} su ${p.totale}`;

  const mostrata = unitaMostrata();
  $("unita").innerHTML = stato.unita.map((_, i) =>
    `<button type="button" data-unita="${i}" aria-current="${i === mostrata}" aria-label="Unità ${i + 1}">${i + 1}</button>`
  ).join("");
  $("unita").querySelectorAll("[data-unita]").forEach((b) => {
    b.onclick = () => { fermaSessione(); stato.partenza = Number(b.dataset.unita); salva(); disegna(); };
  });
  const attivo = $("unita").querySelector('[aria-current="true"]');
  const barra = $("unita");
  if (attivo && barra.scrollWidth > barra.clientWidth) {
    barra.scrollLeft = attivo.offsetLeft - (barra.clientWidth - attivo.offsetWidth) / 2;
  }

  const passo = sessione.piano[sessione.indice];
  $("passo-nome").textContent = passo ? passo.label || passo.type : "Pronto";
  $("passo-avanzamento").textContent = passo
    ? `passo ${sessione.indice + 1} di ${sessione.piano.length}` + (passo.repetitions > 1
      ? ` · ripetizione ${sessione.ripetizione + 1}/${passo.repetitions}` : "")
    : "";
  $("istruzione").textContent = passo ? passo.instruction : "Scegli da dove partire e premi Ascolta.";
  const nascondi = passo?.hideText && !sessione.mostraRisposta;
  $("testo-passo").className = "testo" + (nascondi ? " nascosto" : "");
  $("testo-passo").textContent = passo
    ? (nascondi ? "Testo nascosto: richiama a memoria, poi conferma."
      : (passo.metadata?.target && sessione.mostraRisposta ? passo.metadata.target : passo.content))
    : (stato.unita[mostrata] ?? "");

  $("play").textContent = sessione.attiva ? "⏸ Pausa" : "▶ Ascolta";
  $("continua").hidden = !sessione.inAttesa;
  $("debug").textContent = sessione.piano.length
    ? [`MODO: ${stato.modo.toUpperCase()}`, ""].concat(
      sessione.piano.map((s, i) =>
        `${String(i + 1).padStart(2, "0")} ${s.label || s.type}${s.repetitions > 1 ? ` ×${s.repetitions}` : ""} [${s.type}]`)
    ).join("\n")
    : "Premi Ascolta per generare la sequenza.";
}

const avvisa = (testo, allerta = false) => {
  $("stato").textContent = testo;
  $("stato").className = "stato" + (allerta ? " avviso" : "");
};

/* === sessione === */

function dividi() {
  stato.testo = $("testo").value;
  try {
    stato.unita = segmenta(stato.modo, stato.testo);
  } catch (errore) {
    stato.unita = [];
    avvisa(errore.message, true);
  }
  if (stato.partenza >= stato.unita.length) stato.partenza = 0;
  if (Number.isInteger(stato.fine) && stato.fine >= stato.unita.length) stato.fine = null;
  sessione.piano = [];
  disegna();
}

function generaPiano() {
  const p = porzione();
  const parametri = { ...stato.parametri };
  // Chi sceglie un pezzo vuole quel pezzo, non la lettura dell'intero testo.
  if (p.da > 0 || p.a < p.totale - 1) parametri.fullTextRepeats = 0;
  return costruisciPiano(stato.modo, stato.unita, p.da, parametri, p.a);
}

function fermaSessione() {
  clearTimeout(sessione.timer);
  speechSynthesis.cancel();
  Object.assign(sessione, {
    piano: [], indice: 0, ripetizione: 0, inCorso: null,
    attiva: false, inAttesa: false, mostraRisposta: false,
  });
  stato.transizioni = {};
}

async function avviaOPausa() {
  if (!stato.unita.length) return avvisa("Prima scrivi un testo e dividilo in unità.", true);
  if (sessione.inAttesa) return avvisa("Completa la risposta e premi «Ho risposto».");
  if (sessione.attiva) {
    sessione.attiva = false;
    speechSynthesis.cancel();
    clearTimeout(sessione.timer);
    avvisa("In pausa");
    return disegna();
  }
  if (!sessione.piano.length || sessione.indice >= sessione.piano.length) {
    try {
      sessione.piano = generaPiano();
    } catch (errore) {
      return avvisa(errore.message, true);
    }
    if (!sessione.piano.length) return avvisa("Nessuna azione generata per questa modalità.", true);
    sessione.indice = 0;
    sessione.ripetizione = 0;
  }
  sessione.attiva = true;
  disegna();
  await eseguiPasso();
}

async function eseguiPasso() {
  if (!sessione.attiva) return;
  if (sessione.indice >= sessione.piano.length) {
    sessione.attiva = false;
    avvisa("Sessione completata.");
    return disegna();
  }
  const passo = sessione.piano[sessione.indice];
  // Su un passo lungo si recita dall'inizio: si evidenzia la prima unità.
  sessione.inCorso = passo.blockIndexes.length > 2
    ? passo.blockIndexes[0] : passo.blockIndexes.at(-1);
  sessione.mostraRisposta = false;
  disegna();

  if (passo.audioActive) {
    avvisa("In ascolto…");
    await pronuncia(passo.audioText || passo.content);
    if (!sessione.attiva) return;
  }
  if (passo.requireUserAction) {
    sessione.inAttesa = true;
    avvisa(passo.pauseSeconds
      ? `Rispondi senza guardare: almeno ${passo.pauseSeconds} secondi.`
      : "Rispondi senza guardare, poi premi «Ho risposto».");
    return disegna();
  }
  passoSuccessivo();
}

function passoSuccessivo() {
  const passo = sessione.piano[sessione.indice];
  sessione.ripetizione += 1;
  if (sessione.ripetizione >= Math.max(1, passo.repetitions)) {
    sessione.indice += 1;
    sessione.ripetizione = 0;
  }
  sessione.timer = setTimeout(eseguiPasso, 350);
}

function confermaRisposta() {
  if (!sessione.inAttesa) return;
  const passo = sessione.piano[sessione.indice];
  const daConfrontare = passo.hideText || passo.metadata?.target;
  if (daConfrontare && !sessione.mostraRisposta) {
    sessione.mostraRisposta = true;
    $("continua").textContent = "Continua";
    avvisa("Confronta la risposta, poi continua.");
    return disegna();
  }
  sessione.inAttesa = false;
  sessione.mostraRisposta = false;
  $("continua").textContent = "Ho risposto";
  disegna();
  passoSuccessivo();
}

/* Transition training: un collegamento saltato si ripete da solo, senza
   ricominciare dalla prima unità. */
function segnalaCollegamentoDebole() {
  const passo = sessione.piano[sessione.indice];
  if (!passo || passo.type !== "link" || passo.blockIndexes.length !== 2) {
    return avvisa("Il rinforzo vale sui passi di collegamento fra due unità.");
  }
  if (!MODI_CON_RINFORZO.includes(stato.modo)) {
    return avvisa("In questa modalità il rinforzo per coppia non si applica.");
  }
  const [precedente, corrente] = passo.blockIndexes;
  const chiave = chiaveTransizione(precedente, corrente);
  stato.transizioni[chiave] = aggiornaStato(stato.transizioni[chiave] ?? "unknown", false);
  if (sessione.piano[sessione.indice + 1]?.metadata?.transition === chiave) return;
  sessione.piano.splice(sessione.indice + 1, 0,
    ...rinforza(stato.modo, stato.unita, precedente, corrente, stato.parametri));
  avvisa(`Collegamento ${chiave} da rinforzare: lo ripetiamo subito.`);
  disegna();
}

/* === avvio === */

carica();
$("testo").value = stato.testo;
$("lingua").value = stato.lingua;
disegnaModi();
aggiornaElencoVoci();
dividi();

$("testo").addEventListener("input", () => { stato.testo = $("testo").value; salva(); });
$("lingua").addEventListener("change", (e) => {
  stato.lingua = e.target.value;
  stato.voce = "";
  fermaSessione();
  aggiornaElencoVoci();
  salva();
  disegna();
});
$("voce").addEventListener("change", (e) => { stato.voce = e.target.value; salva(); });
$("dividi").addEventListener("click", () => { fermaSessione(); dividi(); });
$("da").addEventListener("change", (e) => {
  fermaSessione();
  stato.partenza = Math.max(0, Number(e.target.value) - 1);
  salva(); disegna();
});
$("a").addEventListener("change", (e) => {
  fermaSessione();
  stato.fine = Math.max(0, Number(e.target.value) - 1);
  salva(); disegna();
});
$("tutto").addEventListener("click", () => {
  fermaSessione();
  stato.partenza = 0;
  stato.fine = null;
  salva(); disegna();
});
$("play").addEventListener("click", avviaOPausa);
$("continua").addEventListener("click", confermaRisposta);
$("stop").addEventListener("click", () => { fermaSessione(); avvisa("Fermato."); disegna(); });
$("indietro").addEventListener("click", () => {
  fermaSessione();
  stato.partenza = Math.max(0, unitaMostrata() - 1);
  salva(); disegna();
});
$("avanti").addEventListener("click", () => {
  fermaSessione();
  stato.partenza = Math.min(stato.unita.length - 1, unitaMostrata() + 1);
  salva(); disegna();
});
$("istruzione").addEventListener("dblclick", segnalaCollegamentoDebole);

if ("serviceWorker" in navigator) {
  navigator.serviceWorker.register("sw.js").catch(() => {
    avvisa("Funziona, ma senza modalità offline.");
  });
}

// Per i test end-to-end.
window.memonote = { stato, sessione, porzione, generaPiano, segnalaCollegamentoDebole };
