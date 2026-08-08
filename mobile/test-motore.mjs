/* Le sequenze del motore JS devono coincidere con quelle del motore Python.
   Esegui: node mobile/test-motore.mjs */

import assert from "node:assert/strict";
import {
  costruisciPiano, segmenta, rinforza, chiaveTransizione, aggiornaStato,
  modalitaDisponibili, frasi, etichetta, indiceDa,
} from "./learning-modes.js";

const etichette = (piano) => piano.map((p) => p.label);
const prove = [];
const prova = (nome, fn) => prove.push([nome, fn]);

const SENZA_FULL = { newBlockRepeats: 1, linkRepeats: 1, cumulativeRepeats: 1, fullTextRepeats: 0 };

prova("poesia: A B AB C BC ABC D CD ABCD", () => {
  const piano = costruisciPiano("poetry", ["A", "B", "C", "D"], 0, SENZA_FULL);
  assert.deepEqual(etichette(piano), ["A", "B", "A+B", "C", "B+C", "A+B+C", "D", "C+D", "A+B+C+D"]);
});

prova("poesia: ripetizioni configurabili", () => {
  const piano = costruisciPiano("poetry", ["A", "B"], 0,
    { newBlockRepeats: 9, linkRepeats: 5, cumulativeRepeats: 1, fullTextRepeats: 0 });
  assert.deepEqual(piano.map((p) => p.repetitions), [9, 9, 5]);
});

prova("poesia: partenza dalla sesta unità non torna all'inizio", () => {
  const piano = costruisciPiano("poetry", [..."ABCDEFGH"], 5, SENZA_FULL);
  assert.deepEqual(etichette(piano), ["F", "G", "F+G", "H", "G+H", "F+G+H"]);
  assert.ok(piano.every((p) => Math.min(...p.blockIndexes) >= 5));
});

prova("corano: struttura ayah, rabt, cumulativa con N configurabile", () => {
  const piano = costruisciPiano("quran", ["A", "B", "C", "D"], 0,
    { variant: "custom", ayahRepeats: 5, linkRepeats: 5, cumulativeRepeats: 5 });
  assert.deepEqual(etichette(piano), ["A", "B", "A+B", "C", "B+C", "A+B+C", "D", "C+D", "A+B+C+D"]);
  assert.ok(piano.every((p) => p.repetitions === 5));
  assert.deepEqual(piano.map((p) => p.phase).slice(0, 3), ["memorization", "memorization", "rabt"]);
});

prova("corano: ayah lunga divisa solo sui marcatori espliciti", () => {
  const piano = costruisciPiano("quran", ["primo || secondo", "B"], 0, { variant: "3x3" });
  assert.deepEqual(etichette(piano).slice(0, 3), ["A1", "A2", "A1+A2"]);
  assert.equal(piano[3].label, "A");
  assert.equal(piano[3].content, "primo secondo");
});

prova("testo: segmentazione semantica, mai a metà frase", () => {
  assert.deepEqual(
    segmenta("text", "Napoleone nacque ad Ajaccio nel 1769. Morì nel 1821."),
    ["Napoleone nacque ad Ajaccio nel 1769.", "Morì nel 1821."],
  );
});

prova("scientifico: recall, relazione, ricostruzione, applicazione", () => {
  const piano = costruisciPiano("scientific", ["A", "B", "C"], 0, {});
  assert.deepEqual(piano.map((p) => p.phase), [
    "present", "recall", "present", "relationship", "reconstruction",
    "present", "relationship", "reconstruction", "application",
  ]);
});

prova("matematica: worked example, previsione, fading, misto", () => {
  const piano = costruisciPiano("mathematics", ["A", "B", "C", "D", "E"], 0, {});
  assert.deepEqual(piano.map((p) => p.phase), [
    "worked_example", "step_prediction", "guided_practice",
    "reduced_guidance", "independent_practice", "mixed_problem",
  ]);
});

prova("lingua: input, comprensione, imitazione, richiamo, output, transfer", () => {
  const piano = costruisciPiano("language",
    ["Where are you going? || Dove stai andando? || Where is she going?"], 0, {});
  assert.deepEqual(piano.map((p) => p.phase), [
    "input", "input_with_text", "comprehension", "imitation", "retrieval", "output", "transfer",
  ]);
  assert.equal(piano.at(-1).content, "Where is she going?");
});

prova("personalizzato: sequenza scritta dall'utente", () => {
  const piano = costruisciPiano("custom", ["uno", "due", "tre"], 0,
    { sequence: "FULL A×3 B×3 AB×2 C×3 BC×2 ?ABC" });
  assert.deepEqual(etichette(piano), ["FULL", "A", "B", "A+B", "C", "B+C", "? A+B+C"]);
  assert.deepEqual(piano.map((p) => p.repetitions), [1, 3, 3, 2, 3, 2, 1]);
  assert.equal(piano.at(-1).hideText, true);
  assert.equal(piano.at(-1).audioActive, false);
});

prova("personalizzato: token invalido e unità inesistente danno errore", () => {
  assert.throws(() => costruisciPiano("custom", ["uno"], 0, { sequence: "Z" }), /non esiste/);
  assert.throws(() => costruisciPiano("custom", ["uno"], 0, { sequence: "A!!" }), /non riconosciuto/);
});

prova("porzione: dalla quarta alla sesta", () => {
  const piano = costruisciPiano("poetry", [..."ABCDEFGHIJ"], 3, SENZA_FULL, 5);
  assert.deepEqual(etichette(piano), ["D", "E", "D+E", "F", "E+F", "D+E+F"]);
});

prova("porzione: il passo completo resta dentro la porzione", () => {
  const piano = costruisciPiano("text", [..."ABCDEFGHIJ"], 3,
    { newBlockRepeats: 1, linkRepeats: 1, cumulativeRepeats: 1, fullTextRepeats: 1 }, 5);
  assert.deepEqual(piano[0].blocks, ["D", "E", "F"]);
});

prova("porzione: vale per tutte e sette le modalità", () => {
  for (const modo of ["poetry", "quran", "text", "scientific", "mathematics", "language", "custom"]) {
    const parametri = modo === "custom" ? { sequence: "FULL" } : {};
    const piano = costruisciPiano(modo, [..."ABCDEFGHIJ"], 2, parametri, 4);
    const usati = new Set(piano.flatMap((p) => p.blockIndexes));
    assert.ok([...usati].every((i) => i >= 2 && i <= 4), `${modo}: ${[...usati]}`);
  }
});

prova("rinforzo: ripete solo la coppia debole, non riparte da A", () => {
  const passi = rinforza("poetry", ["uno", "due", "tre"], 1, 2);
  assert.deepEqual(etichette(passi), ["B", "C", "B+C"]);
  assert.ok(passi.every((p) => p.metadata.transition === "B->C"));
});

prova("rinforzo: solo per le modalità verbatim", () => {
  for (const modo of ["poetry", "quran", "text"]) {
    assert.ok(rinforza(modo, ["uno", "due"], 0, 1).length);
  }
  for (const modo of ["scientific", "mathematics", "language", "custom"]) {
    assert.deepEqual(rinforza(modo, ["uno", "due"], 0, 1), []);
  }
});

prova("stato transizione: scende a weak, risale di un gradino", () => {
  assert.equal(chiaveTransizione(1, 2), "B->C");
  assert.equal(aggiornaStato("unknown", true), "acceptable");
  assert.equal(aggiornaStato("acceptable", true), "strong");
  assert.equal(aggiornaStato("strong", false), "weak");
  assert.equal(aggiornaStato("weak", true), "acceptable");
});

prova("etichette oltre la Z", () => {
  assert.equal(etichetta(0), "A");
  assert.equal(etichetta(25), "Z");
  assert.equal(etichetta(26), "AA");
  assert.equal(indiceDa("AA"), 26);
  assert.equal(indiceDa("non valido"), -1);
});

prova("sette modalità disponibili", () => {
  assert.deepEqual(modalitaDisponibili().map((m) => m.key),
    ["poetry", "quran", "text", "scientific", "mathematics", "language", "custom"]);
});

prova("frasi: non spezza a metà, rispetta i paragrafi", () => {
  assert.deepEqual(frasi("Uno. Due!\n\nTre?"), ["Uno.", "Due!", "Tre?"]);
});

let falliti = 0;
for (const [nome, fn] of prove) {
  try {
    fn();
    console.log(`  ok  ${nome}`);
  } catch (errore) {
    falliti += 1;
    console.error(`FALLITO  ${nome}\n         ${errore.message}`);
  }
}
console.log(`\n${prove.length - falliti}/${prove.length} test superati`);
process.exit(falliti ? 1 : 0);
