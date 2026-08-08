/* Motore di apprendimento di MemoNote, portato da learning_modes/*.py.
   Le sequenze sono le stesse: i test in test-motore.mjs confrontano gli output
   con quelli attesi dai test Python, così le due versioni non divergono. */

export const TIPI_PASSO = new Set([
  "listen", "read", "repeat", "recall", "link", "cumulative",
  "explain", "predict", "solve", "produce", "transfer",
]);

function passo(tipo, contenuto, etichette, indici, extra = {}) {
  if (!TIPI_PASSO.has(tipo)) throw new Error(`Tipo passo non supportato: ${tipo}`);
  const ripetizioni = Math.max(1, extra.repetitions ?? 1);
  return {
    type: tipo,
    content: contenuto,
    blocks: etichette,
    blockIndexes: indici,
    repetitions: ripetizioni,
    hideText: Boolean(extra.hideText),
    audioActive: extra.audioActive ?? true,
    pauseForResponse: Boolean(extra.pauseForResponse),
    pauseSeconds: extra.pauseSeconds ?? 0,
    requireUserAction: Boolean(extra.requireUserAction),
    instruction: extra.instruction ?? "",
    label: extra.label ?? "",
    audioText: extra.audioText || contenuto,
    phase: extra.phase ?? "",
    metadata: extra.metadata ?? {},
  };
}

/* === segmentazione === */

export function normalizza(testo) {
  return String(testo ?? "")
    .replace(/\r\n?/g, "\n")
    .replace(/[ \t]+\n/g, "\n")
    .replace(/\n[ \t]+/g, "\n")
    .replace(/\n{3,}/g, "\n\n")
    .trim();
}

const righe = (t) => normalizza(t).split("\n").map((r) => r.trim()).filter(Boolean);
const perAsterisco = (t) => normalizza(t).split("*").map((p) => p.trim()).filter(Boolean);

// Taglia solo a fine frase o paragrafo, mai ogni N parole.
export function frasi(testo) {
  const risultato = [];
  for (const paragrafo of normalizza(testo).split(/\n+/)) {
    const trovate = paragrafo.match(/[^.!?。！？]+[.!?。！？]+["'»”’)]*|[^.!?。！？]+$/g) || [];
    risultato.push(...trovate.map((f) => f.trim()).filter(Boolean));
  }
  return risultato;
}

function paragrafi(testo) {
  const fonte = normalizza(testo);
  const blocchi = fonte.split(/\n\s*\n/).map((p) => p.trim()).filter(Boolean);
  if (blocchi.length > 1) return blocchi;
  const linee = righe(fonte);
  return linee.length ? linee : (fonte ? [fonte] : []);
}

export function etichetta(indice) {
  let valore = Number(indice) + 1;
  let nome = "";
  while (valore > 0) {
    const resto = (valore - 1) % 26;
    nome = String.fromCharCode(65 + resto) + nome;
    valore = Math.floor((valore - 1) / 26);
  }
  return nome;
}

export function indiceDa(nome) {
  const testo = String(nome ?? "").trim().toUpperCase();
  if (!testo || !/^[A-Z]+$/.test(testo)) return -1;
  let valore = 0;
  for (const carattere of testo) valore = valore * 26 + (carattere.charCodeAt(0) - 64);
  return valore - 1;
}

const unisci = (blocchi, indici) => indici.map((i) => blocchi[i]).join("\n");
const intero = (parametri, nome, predefinito, minimo = 1) => {
  const valore = Number(parametri?.[nome]);
  return Number.isFinite(valore) ? Math.max(minimo, Math.trunc(valore)) : predefinito;
};

/* === le sette modalità === */

const POESIA = {
  key: "poetry",
  label: "Poesia",
  defaults: { newBlockRepeats: 2, linkRepeats: 2, cumulativeRepeats: 1, fullTextRepeats: 1 },
  segment: (t, custom) => (custom ? perAsterisco(t) : righe(t)),
  build(blocchi, inizio, p) {
    const ordine = [...blocchi.keys()].slice(inizio);
    const nuovo = intero(p, "newBlockRepeats", 2);
    const legame = intero(p, "linkRepeats", 2);
    const catena = intero(p, "cumulativeRepeats", 1);
    const completo = intero(p, "fullTextRepeats", 1, 0);
    const passi = [];
    if (completo) {
      passi.push(passo("read", unisci(blocchi, ordine), ordine.map(etichetta), ordine, {
        repetitions: completo, label: "FULL", phase: "whole",
        instruction: "Ascolta o leggi il testo completo, mantenendo ritmo e continuità.",
      }));
    }
    ordine.forEach((indice, posizione) => {
      const nome = etichetta(indice);
      passi.push(passo("repeat", blocchi[indice], [nome], [indice], {
        repetitions: nuovo, label: nome, phase: "part",
        instruction: `Ripeti il verso ${nome}.`,
      }));
      if (posizione) {
        const coppia = [ordine[posizione - 1], indice];
        const nomi = coppia.map(etichetta);
        passi.push(passo("link", unisci(blocchi, coppia), nomi, coppia, {
          repetitions: legame, label: nomi.join("+"), phase: "linking",
          instruction: "Collega il verso precedente al nuovo verso.",
        }));
      }
      if (posizione >= 2) {
        const finoAQui = ordine.slice(0, posizione + 1);
        const nomi = finoAQui.map(etichetta);
        passi.push(passo("cumulative", unisci(blocchi, finoAQui), nomi, finoAQui, {
          repetitions: catena, label: nomi.join("+"), phase: "cumulative",
          instruction: "Recita dall'inizio della porzione fino al nuovo verso.",
        }));
      }
    });
    if (completo) {
      passi.push(passo("recall", unisci(blocchi, ordine), ordine.map(etichetta), ordine, {
        repetitions: completo, hideText: true, audioActive: false,
        pauseForResponse: true, requireUserAction: true,
        pauseSeconds: intero(p, "recallPause", 0, 0),
        label: "FULL", phase: "whole_recall",
        instruction: "Recita il testo completo senza guardare, poi continua.",
      }));
    }
    return passi;
  },
};

const CORANO = {
  key: "quran",
  label: "Corano / Hifz",
  defaults: { variant: "3x3", ayahRepeats: 3, linkRepeats: 3, cumulativeRepeats: 3, segmentRepeats: 3 },
  segment(testo, custom) {
    if (custom) return perAsterisco(testo);
    const linee = righe(testo);
    if (linee.length > 1) return linee;
    const fonte = linee[0] || "";
    // Solo un marcatore esplicito di fine ayah: nessun taglio arbitrario.
    if (fonte.includes("۝")) {
      const parti = fonte.match(/.*?۝[٠-٩\d]*(?=\s|$)|.+$/g) || [];
      return parti.map((p) => p.trim()).filter(Boolean);
    }
    return linee;
  },
  build(blocchi, inizio, p) {
    const preset = { "3x3": 3, "5x5": 5, "10x10": 10 }[String(p?.variant ?? "3x3")];
    const ayah = preset ?? intero(p, "ayahRepeats", 3);
    const legame = preset ?? intero(p, "linkRepeats", 3);
    const catena = preset ?? intero(p, "cumulativeRepeats", 3);
    const perSegmento = intero(p, "segmentRepeats", ayah);
    const ordine = [...blocchi.keys()].slice(inizio);
    const testoAyah = blocchi.map((b) => b.split("||").map((s) => s.trim()).filter(Boolean).join(" "));
    const passi = [];
    ordine.forEach((indice, posizione) => {
      const nome = etichetta(indice);
      const segmenti = blocchi[indice].split("||").map((s) => s.trim()).filter(Boolean);
      if (segmenti.length > 1) {
        const imparati = [];
        segmenti.forEach((segmento, i) => {
          imparati.push(segmento);
          passi.push(passo("repeat", segmento, [`${nome}${i + 1}`], [indice], {
            repetitions: perSegmento, label: `${nome}${i + 1}`, phase: "ayah_segment",
            instruction: "Memorizza il segmento naturale dell'ayah.",
            metadata: { ayah: nome, segment: i + 1 },
          }));
          if (i) {
            const nomi = imparati.map((_, k) => `${nome}${k + 1}`).join("+");
            passi.push(passo("link", imparati.join(" "), [nomi], [indice], {
              repetitions: legame, label: nomi, phase: "intra_ayah_link",
              instruction: "Collega i segmenti e ricomponi l'ayah.",
              metadata: { ayah: nome },
            }));
          }
        });
      }
      passi.push(passo("repeat", testoAyah[indice], [nome], [indice], {
        repetitions: ayah, label: nome, phase: "memorization",
        instruction: `Memorizza l'ayah ${nome}.`,
      }));
      if (posizione) {
        const coppia = [ordine[posizione - 1], indice];
        const nomi = coppia.map(etichetta);
        passi.push(passo("link", coppia.map((i) => testoAyah[i]).join("\n"), nomi, coppia, {
          repetitions: legame, label: nomi.join("+"), phase: "rabt",
          instruction: "Rabt: consolida la fine dell'ayah precedente e l'inizio della successiva.",
        }));
      }
      if (posizione >= 2) {
        const finoAQui = ordine.slice(0, posizione + 1);
        const nomi = finoAQui.map(etichetta);
        passi.push(passo("cumulative", finoAQui.map((i) => testoAyah[i]).join("\n"), nomi, finoAQui, {
          repetitions: catena, label: nomi.join("+"), phase: "cumulative_recitation",
          instruction: "Recita cumulativamente tutte le ayah della porzione.",
        }));
      }
    });
    return passi;
  },
};

const TESTO = {
  key: "text",
  label: "Testo / Discorso",
  defaults: { newBlockRepeats: 1, linkRepeats: 1, cumulativeRepeats: 1, fullTextRepeats: 1 },
  segment: (t, custom) => (custom ? perAsterisco(t) : frasi(t)),
  build(blocchi, inizio, p) {
    const ordine = [...blocchi.keys()].slice(inizio);
    const completo = intero(p, "fullTextRepeats", 1, 0);
    const passi = [];
    if (completo) {
      passi.push(passo("read", unisci(blocchi, ordine), ordine.map(etichetta), ordine, {
        repetitions: completo, label: "FULL", phase: "whole",
        instruction: "Ascolta il testo completo prima di lavorare sulle parti.",
      }));
    }
    ordine.forEach((indice, posizione) => {
      const nome = etichetta(indice);
      passi.push(passo("repeat", blocchi[indice], [nome], [indice], {
        repetitions: intero(p, "newBlockRepeats", 1), label: nome, phase: "part",
        instruction: "Ripeti l'unità semantica completa.",
      }));
      if (posizione) {
        const coppia = ordine.slice(posizione - 1, posizione + 1);
        const nomi = coppia.map(etichetta);
        passi.push(passo("link", unisci(blocchi, coppia), nomi, coppia, {
          repetitions: intero(p, "linkRepeats", 1), label: nomi.join("+"), phase: "linking",
          instruction: "Collega le due unità senza interrompere il significato.",
        }));
      }
      if (posizione >= 2) {
        const finoAQui = ordine.slice(0, posizione + 1);
        const nomi = finoAQui.map(etichetta);
        passi.push(passo("cumulative", unisci(blocchi, finoAQui), nomi, finoAQui, {
          repetitions: intero(p, "cumulativeRepeats", 1), label: nomi.join("+"), phase: "cumulative",
          instruction: "Ripeti la porzione dall'inizio fino all'unità nuova.",
        }));
      }
    });
    if (completo) {
      passi.push(passo("recall", unisci(blocchi, ordine), ordine.map(etichetta), ordine, {
        repetitions: completo, hideText: true, audioActive: false,
        pauseForResponse: true, requireUserAction: true,
        pauseSeconds: intero(p, "recallPause", 0, 0),
        label: "FULL", phase: "whole_recall",
        instruction: "Ricostruisci il testo completo senza guardare, poi continua.",
      }));
    }
    return passi;
  },
};

const SCIENTIFICO = {
  key: "scientific",
  label: "Scientifico / Concettuale",
  defaults: { recallPause: 8, askRelationships: true, includeApplication: true },
  segment: (t, custom) => (custom ? perAsterisco(t) : paragrafi(t)),
  build(blocchi, inizio, p) {
    const ordine = [...blocchi.keys()].slice(inizio);
    const pausa = intero(p, "recallPause", 8, 0);
    const chiediRelazioni = p?.askRelationships ?? true;
    const passi = [];
    ordine.forEach((indice, posizione) => {
      const nome = etichetta(indice);
      passi.push(passo("read", blocchi[indice], [nome], [indice], {
        label: nome, phase: "present",
        instruction: `Presenta e comprendi il concetto ${nome}.`,
      }));
      if (posizione === 0) {
        passi.push(passo("recall", blocchi[indice], [nome], [indice], {
          hideText: true, audioActive: false, pauseForResponse: true, pauseSeconds: pausa,
          requireUserAction: true, label: `Recall ${nome}`, phase: "recall",
          instruction: `Nascondi il testo: spiega ${nome} con parole tue.`,
        }));
        return;
      }
      const relazione = [ordine[posizione - 1], indice];
      const nomiRelazione = relazione.map(etichetta);
      if (chiediRelazioni) {
        passi.push(passo("explain", relazione.map((i) => blocchi[i]).join("\n"), nomiRelazione, relazione, {
          hideText: true, audioActive: false, pauseForResponse: true, pauseSeconds: pausa,
          requireUserAction: true, label: `Relazione ${nomiRelazione.join("+")}`, phase: "relationship",
          instruction: `Qual è il rapporto tra ${nomiRelazione[0]} e ${nomiRelazione[1]}? Spiegalo senza guardare.`,
        }));
      }
      const finoAQui = ordine.slice(0, posizione + 1);
      const nomi = finoAQui.map(etichetta);
      passi.push(passo("recall", finoAQui.map((i) => blocchi[i]).join("\n"), nomi, finoAQui, {
        hideText: true, audioActive: false, pauseForResponse: true, pauseSeconds: pausa,
        requireUserAction: true, label: `Recall ${nomi.join("+")}`, phase: "reconstruction",
        instruction: `Ricostruisci e spiega ${nomi.join("+")} con parole tue.`,
      }));
    });
    if (p?.includeApplication ?? true) {
      const nomi = ordine.map(etichetta);
      passi.push(passo("solve", ordine.map((i) => blocchi[i]).join("\n"), nomi, ordine, {
        hideText: true, audioActive: false, pauseForResponse: true, pauseSeconds: pausa,
        requireUserAction: true, label: "APPLICA", phase: "application",
        instruction: "Fai un esempio o descrivi cosa succederebbe se una condizione cambiasse.",
      }));
    }
    return passi;
  },
};

const MATEMATICA = {
  key: "mathematics",
  label: "Matematica",
  defaults: { predictNextStep: true, showStepByStep: true, responsePause: 8, includeMixedProblem: true },
  segment: (t, custom) => (custom ? perAsterisco(t) : paragrafi(t)),
  build(blocchi, inizio, p) {
    const ordine = [...blocchi.keys()].slice(inizio);
    const pausa = intero(p, "responsePause", 8, 0);
    const primo = ordine[0];
    const passi = [passo("read", blocchi[primo], [etichetta(primo)], [primo], {
      label: "ESEMPIO SVOLTO", phase: "worked_example",
      instruction: "Studia il problema e tutti i passaggi della soluzione.",
      metadata: { guidance: "worked_example" },
    })];
    if (ordine.length === 1) return passi;

    const secondo = ordine[1];
    const comune = {
      audioActive: false, pauseForResponse: true, pauseSeconds: pausa, requireUserAction: true,
    };
    if (p?.predictNextStep ?? true) {
      passi.push(passo("predict", blocchi[secondo], [etichetta(secondo)], [secondo], {
        ...comune, label: "PREVEDI", phase: "step_prediction",
        instruction: "Problema simile: osserva il primo passaggio e prevedi quello successivo.",
        metadata: { guidance: "first_steps_shown" },
      }));
    }
    passi.push(passo("solve", blocchi[secondo], [etichetta(secondo)], [secondo], {
      ...comune, label: "PRATICA GUIDATA", phase: "guided_practice",
      instruction: "Completa i passaggi mancanti usando l'esempio come guida.",
      metadata: { guidance: "high" },
    }));
    if (ordine.length >= 3) {
      const terzo = ordine[2];
      passi.push(passo("solve", blocchi[terzo], [etichetta(terzo)], [terzo], {
        ...comune, label: "AIUTO RIDOTTO", phase: "reduced_guidance",
        instruction: "Risolvi il nuovo problema: è mostrata solo una parte iniziale dell'aiuto.",
        metadata: { guidance: "reduced" },
      }));
    }
    if (ordine.length >= 4) {
      const quarto = ordine[3];
      passi.push(passo("solve", blocchi[quarto], [etichetta(quarto)], [quarto], {
        ...comune, label: "PROBLEMA AUTONOMO", phase: "independent_practice",
        instruction: "Risolvi il problema senza passaggi mostrati.",
        metadata: { guidance: "none" },
      }));
    }
    if ((p?.includeMixedProblem ?? true) && ordine.length >= 5) {
      const misto = ordine[4];
      passi.push(passo("solve", blocchi[misto], [etichetta(misto)], [misto], {
        ...comune, label: "PROBLEMA MISTO", phase: "mixed_problem",
        instruction: "Scegli prima la strategia adatta, poi risolvi il problema differente.",
        metadata: { guidance: "strategy_selection" },
      }));
    }
    return passi;
  },
};

const LINGUA = {
  key: "language",
  label: "Lingua straniera",
  defaults: {
    variant: "sentence", audioRepeats: 1, showTranslation: true, recallWithoutText: true,
    includeProduction: true, includeTransfer: true, responsePause: 5,
    nativeLanguage: "Italiano", targetLanguage: "Lingua da imparare",
  },
  segment: (t, custom) => (custom ? perAsterisco(t) : righe(t)),
  build(blocchi, inizio, p) {
    const pausa = intero(p, "responsePause", 5, 0);
    const ripetizioniAudio = intero(p, "audioRepeats", 1);
    const variante = String(p?.variant ?? "sentence");
    const passi = [];
    for (let indice = inizio; indice < blocchi.length; indice += 1) {
      const [bersaglio, madre, variazione] = (() => {
        const parti = blocchi[indice].split("||").map((x) => x.trim());
        return [parti[0] ?? "", parti[1] ?? "", parti[2] ?? ""];
      })();
      const nome = etichetta(indice);
      const comune = {
        audioActive: false, pauseForResponse: true, pauseSeconds: pausa, requireUserAction: true,
      };
      passi.push(passo("listen", bersaglio, [nome], [indice], {
        repetitions: ripetizioniAudio, hideText: true, label: `${nome} · ASCOLTA`,
        phase: "input", instruction: "Ascolta senza leggere.", audioText: bersaglio,
      }));
      passi.push(passo("read", bersaglio, [nome], [indice], {
        label: `${nome} · ASCOLTA + LEGGI`, phase: "input_with_text",
        instruction: "Ascolta di nuovo seguendo il testo.", audioText: bersaglio,
      }));
      if (p?.showTranslation ?? true) {
        passi.push(passo("read", madre || "Aggiungi la traduzione dopo || per mostrarla qui.",
          [nome], [indice], {
            audioActive: false, label: `${nome} · SIGNIFICATO`, phase: "comprehension",
            instruction: "Comprendi il significato prima di imitare.",
            metadata: { missingTranslation: !madre },
          }));
      }
      passi.push(passo("repeat", bersaglio, [nome], [indice], {
        audioActive: true, pauseForResponse: true, pauseSeconds: pausa, requireUserAction: true,
        label: `${nome} · IMITA`, phase: "imitation",
        instruction: "Ascolta, imita ritmo e pronuncia, poi continua.", audioText: bersaglio,
      }));
      if (p?.recallWithoutText ?? true) {
        passi.push(passo("recall", bersaglio, [nome], [indice], {
          ...comune, hideText: true, label: `${nome} · RICHIAMO`, phase: "retrieval",
          instruction: "Audio e testo spenti: pronuncia la frase da memoria.",
        }));
      }
      if (p?.includeProduction ?? true) {
        passi.push(passo("produce",
          madre || "Richiama il significato e produci la forma nella lingua da imparare.",
          [nome], [indice], {
            ...comune, label: `${nome} · PRODUCI`, phase: "output",
            instruction: "Parti dal significato e produci la frase straniera.",
            metadata: { target: bersaglio },
          }));
      }
      if (p?.includeTransfer ?? true) {
        const richiesta = variazione || (variante === "vocabulary"
          ? "Usa la parola in una frase nuova."
          : "Cambia soggetto, tempo o complemento e produci una frase nuova.");
        passi.push(passo("transfer", richiesta, [nome], [indice], {
          ...comune, label: `${nome} · TRANSFER`, phase: "transfer",
          instruction: "Non ripetere soltanto: riutilizza la struttura in un contesto nuovo.",
          metadata: { target: bersaglio, providedVariation: Boolean(variazione) },
        }));
      }
    }
    return passi;
  },
};

const PERSONALIZZATO = {
  key: "custom",
  label: "Personalizzato",
  defaults: { sequence: "", hideTextPause: 8 },
  segment: (t, custom) => (custom ? perAsterisco(t) : righe(t)),
  build(blocchi, inizio, p) {
    const ordine = [...blocchi.keys()].slice(inizio);
    const pausa = intero(p, "hideTextPause", 8, 0);
    const passi = [];
    for (const token of String(p?.sequence ?? "").replace(/,/g, " ").split(/\s+/).filter(Boolean)) {
      const trovato = token.match(/^(\?)?([A-Za-z+]+)(?:\s*[x×*]\s*(\d+))?$/);
      if (!trovato) throw new Error(`Passo non riconosciuto: «${token}»`);
      const [, nascosto, etichette, ripetizioni] = trovato;
      const tutto = etichette.toUpperCase() === "FULL";
      let indici;
      if (tutto) {
        indici = [...ordine];
      } else {
        const parti = etichette.includes("+") ? etichette.split("+") : [...etichette];
        indici = parti.map((parte) => {
          const i = indiceDa(parte);
          if (!ordine.includes(i)) {
            throw new Error(`L'unità «${parte.toUpperCase()}» non esiste nella porzione scelta`);
          }
          return i;
        });
      }
      const mostrato = tutto ? "FULL" : indici.map(etichetta).join("+");
      const tipo = nascosto ? "recall"
        : tutto ? "read"
        : indici.length === 1 ? "repeat"
        : indici.length === 2 ? "link" : "cumulative";
      passi.push(passo(tipo, unisci(blocchi, indici), indici.map(etichetta), indici, {
        repetitions: Number(ripetizioni || 1),
        hideText: Boolean(nascosto),
        audioActive: !nascosto,
        pauseForResponse: Boolean(nascosto),
        pauseSeconds: nascosto ? pausa : 0,
        requireUserAction: Boolean(nascosto),
        label: (nascosto ? "? " : "") + mostrato,
        phase: "custom",
        instruction: nascosto ? "Richiama a memoria, poi conferma." : "Passo definito da te.",
      }));
    }
    return passi;
  },
};

const MODALITA = [POESIA, CORANO, TESTO, SCIENTIFICO, MATEMATICA, LINGUA, PERSONALIZZATO];
const PER_CHIAVE = new Map(MODALITA.map((m) => [m.key, m]));

const ALIAS = {
  poesia: "poetry", corano: "quran", hifz: "quran", testo: "text",
  scientifico: "scientific", matematica: "mathematics", lingua: "language",
  personalizzato: "custom", personalizzata: "custom",
};

function modalita(chiave) {
  const normalizzata = ALIAS[String(chiave ?? "").toLowerCase()] ?? String(chiave ?? "").toLowerCase();
  const trovata = PER_CHIAVE.get(normalizzata);
  if (!trovata) throw new Error(`Modalità di apprendimento non supportata: ${chiave}`);
  return trovata;
}

export const modalitaDisponibili = () =>
  MODALITA.map((m) => ({ key: m.key, label: m.label, defaults: { ...m.defaults } }));

export const parametriPredefiniti = (chiave) => ({ ...modalita(chiave).defaults });

export const segmenta = (chiave, testo, custom = false) =>
  modalita(chiave).segment(testo, custom);

export function costruisciPiano(chiave, blocchi, inizio = 0, parametri = null, fine = null) {
  let puliti = (blocchi ?? []).map((b) => String(b).trim()).filter(Boolean);
  if (fine !== null && fine !== undefined) {
    puliti = puliti.slice(0, Math.max(Number(inizio), Number(fine)) + 1);
  }
  if (!puliti.length) return [];
  const modo = modalita(chiave);
  const partenza = Math.max(0, Math.min(Number(inizio) || 0, puliti.length - 1));
  return modo.build(puliti, partenza, { ...modo.defaults, ...(parametri ?? {}) });
}

/* === transizioni deboli === */

export const MODI_CON_RINFORZO = ["poetry", "quran", "text"];
const PROMOZIONE = { unknown: "acceptable", weak: "acceptable", acceptable: "strong", strong: "strong" };

export const chiaveTransizione = (precedente, corrente) =>
  `${etichetta(precedente)}->${etichetta(corrente)}`;

export const aggiornaStato = (attuale, riuscito) =>
  (riuscito ? (PROMOZIONE[attuale] ?? "acceptable") : "weak");

/** Rinforza la sola coppia debole: B, C, B+C. Non riparte mai da A. */
export function rinforza(chiave, blocchi, precedente, corrente, parametri = null) {
  const normalizzata = ALIAS[String(chiave ?? "").toLowerCase()] ?? String(chiave ?? "").toLowerCase();
  if (!MODI_CON_RINFORZO.includes(normalizzata) || precedente === corrente) return [];
  for (const indice of [precedente, corrente]) {
    if (!(indice >= 0 && indice < blocchi.length)) {
      throw new Error(`Unità fuori intervallo per il rinforzo: ${indice}`);
    }
  }
  const singolo = intero(parametri, "reinforceRepeats", 1);
  const insieme = intero(parametri, "reinforceLinkRepeats", 2);
  const coppia = [precedente, corrente];
  const nomi = coppia.map(etichetta);
  const passi = coppia.map((indice) => passo("repeat", blocchi[indice], [etichetta(indice)], [indice], {
    repetitions: singolo, label: etichetta(indice), phase: "reinforce",
    instruction: "Rinforzo mirato: ripeti l'unità isolata.",
    metadata: { transition: chiaveTransizione(precedente, corrente) },
  }));
  passi.push(passo("link", unisci(blocchi, coppia), nomi, coppia, {
    repetitions: insieme, label: nomi.join("+"), phase: "reinforce_link",
    instruction: "Ripeti il solo passaggio che è saltato, senza tornare all'inizio.",
    metadata: { transition: chiaveTransizione(precedente, corrente) },
  }));
  return passi;
}
