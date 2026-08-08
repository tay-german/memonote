import json
import unittest

import app
from learning_modes import (
    build_learning_plan,
    build_reinforcement,
    default_parameters,
    segment_content,
    transition_key,
    update_status,
)


def labels(plan):
    return [step["label"] for step in plan]


class PoetryModeTest(unittest.TestCase):
    def test_sequenza_logica_a_b_c_d(self):
        plan = build_learning_plan(
            "poetry", ["A", "B", "C", "D"],
            parameters={
                "newBlockRepeats": 1, "linkRepeats": 1,
                "cumulativeRepeats": 1, "fullTextRepeats": 0,
            },
        )
        self.assertEqual(labels(plan), ["A", "B", "A+B", "C", "B+C", "A+B+C", "D", "C+D", "A+B+C+D"])

    def test_ripetizioni_configurabili_incluso_nove(self):
        plan = build_learning_plan(
            "poetry", ["A", "B"],
            parameters={
                "newBlockRepeats": 9, "linkRepeats": 5,
                "cumulativeRepeats": 1, "fullTextRepeats": 0,
            },
        )
        self.assertEqual([step["repetitions"] for step in plan], [9, 9, 5])

    def test_partenza_dalla_sesta_unita_non_torna_all_inizio(self):
        plan = build_learning_plan(
            "poetry", list("ABCDEFGH"), start=5,
            parameters={
                "newBlockRepeats": 1, "linkRepeats": 1,
                "cumulativeRepeats": 1, "fullTextRepeats": 0,
            },
        )
        self.assertEqual(labels(plan), ["F", "G", "F+G", "H", "G+H", "F+G+H"])
        self.assertTrue(all(min(step["blockIndexes"]) >= 5 for step in plan))

    def test_segmentazione_per_versi(self):
        self.assertEqual(segment_content("poetry", "Primo verso\nSecondo verso"), ["Primo verso", "Secondo verso"])


class QuranModeTest(unittest.TestCase):
    def test_ayah_rabt_e_recitazione_cumulativa(self):
        plan = build_learning_plan(
            "quran", ["A", "B", "C", "D"],
            parameters={
                "variant": "custom", "ayahRepeats": 5,
                "linkRepeats": 5, "cumulativeRepeats": 5,
            },
        )
        self.assertEqual(labels(plan), ["A", "B", "A+B", "C", "B+C", "A+B+C", "D", "C+D", "A+B+C+D"])
        self.assertTrue(all(step["repetitions"] == 5 for step in plan))
        self.assertEqual([step["phase"] for step in plan if step["type"] == "link"], ["rabt", "rabt", "rabt"])

    def test_preset_non_e_magico_ma_configura_n(self):
        for variant, expected in (("3x3", 3), ("5x5", 5), ("10x10", 10)):
            plan = build_learning_plan("quran", ["A", "B"], parameters={"variant": variant})
            self.assertEqual([step["repetitions"] for step in plan], [expected, expected, expected])

    def test_ayah_lunga_usa_solo_segmenti_marcati(self):
        plan = build_learning_plan(
            "quran", ["A1 naturale || A2 naturale"],
            parameters={"variant": "custom", "ayahRepeats": 2, "linkRepeats": 2, "segmentRepeats": 2},
        )
        self.assertEqual(labels(plan), ["A1", "A2", "A1+A2", "A"])
        self.assertEqual(plan[-1]["content"], "A1 naturale A2 naturale")


class TextAndScientificModeTest(unittest.TestCase):
    def test_testo_non_taglia_ogni_n_parole(self):
        long_sentence = " ".join(["parola"] * 80) + "."
        self.assertEqual(segment_content("text", long_sentence), [long_sentence])

    def test_testo_usa_linking_e_cumulativa(self):
        plan = build_learning_plan(
            "text", ["A", "B", "C"],
            parameters={"newBlockRepeats": 1, "linkRepeats": 1, "cumulativeRepeats": 1, "fullTextRepeats": 0},
        )
        self.assertEqual(labels(plan), ["A", "B", "A+B", "C", "B+C", "A+B+C"])

    def test_scientifico_presenta_richiama_spiega_e_applica(self):
        plan = build_learning_plan("scientific", ["A", "B", "C"])
        phases = [step["phase"] for step in plan]
        self.assertEqual(phases[0:2], ["present", "recall"])
        self.assertIn("relationship", phases)
        self.assertIn("reconstruction", phases)
        self.assertEqual(phases[-1], "application")
        for step in plan:
            if step["type"] in {"recall", "explain", "solve"}:
                self.assertTrue(step["requireUserAction"])
                self.assertFalse(step["audioActive"])


class MathematicsModeTest(unittest.TestCase):
    def test_sequenza_per_passaggi_e_fading(self):
        plan = build_learning_plan("mathematics", ["A", "B", "C", "D", "E"])
        self.assertEqual(
            [step["phase"] for step in plan],
            ["worked_example", "step_prediction", "guided_practice", "reduced_guidance", "independent_practice", "mixed_problem"],
        )
        self.assertEqual([step["metadata"]["guidance"] for step in plan], ["worked_example", "first_steps_shown", "high", "reduced", "none", "strategy_selection"])

    def test_non_inventa_problemi_mancanti(self):
        plan = build_learning_plan("mathematics", ["Unico esempio svolto"])
        self.assertEqual(len(plan), 1)
        self.assertEqual(plan[0]["phase"], "worked_example")


class LanguageModeTest(unittest.TestCase):
    def test_input_comprensione_imitazione_retrieval_output_transfer(self):
        plan = build_learning_plan("language", ["Where are you going? || Dove stai andando? || Where is she going?"])
        self.assertEqual(
            [step["phase"] for step in plan],
            ["input", "input_with_text", "comprehension", "imitation", "retrieval", "output", "transfer"],
        )
        self.assertEqual(plan[-1]["content"], "Where is she going?")
        self.assertTrue(plan[4]["hideText"])

    def test_vocabulario_termina_con_frase_nuova_non_sola_traduzione(self):
        plan = build_learning_plan(
            "language", ["dog || cane || The dog is sleeping."],
            parameters={**default_parameters("language"), "variant": "vocabulary"},
        )
        self.assertEqual(plan[-1]["type"], "transfer")
        self.assertEqual(plan[-1]["content"], "The dog is sleeping.")


class LearningEndpointTest(unittest.TestCase):
    def test_endpoint_piano_usa_il_motore_richiesto(self):
        class RichiestaFinta:
            path = "/memo/piano"

            def _leggi_body(self):
                return json.dumps({
                    "mode": "poetry", "blocks": ["A", "B", "C"], "start": 0,
                    "parameters": {"newBlockRepeats": 1, "linkRepeats": 1, "cumulativeRepeats": 1, "fullTextRepeats": 0},
                })

            def _scrivi_json(self, dati, stato_http=200):
                self.risultato = dati
                self.stato_http = stato_http
                return dati

        richiesta = RichiestaFinta()
        app.Handler.do_POST(richiesta)
        self.assertEqual(richiesta.stato_http, 200)
        self.assertEqual(labels(richiesta.risultato["piano"]), ["A", "B", "A+B", "C", "B+C", "A+B+C"])

    def test_endpoint_prepara_usa_segmentazione_del_tipo(self):
        class RichiestaFinta:
            path = "/memo/prepara?tipo=poetry&taglio=auto"

            def _leggi_body(self):
                return "Verso uno\nVerso due"

            def _scrivi_json(self, dati, stato_http=200):
                self.risultato = dati
                self.stato_http = stato_http
                return dati

        richiesta = RichiestaFinta()
        app.Handler.do_POST(richiesta)
        self.assertEqual(richiesta.risultato["unita"], ["Verso uno", "Verso due"])


class PorzioneTest(unittest.TestCase):
    """Si deve poter studiare un pezzo, non per forza fino all'ultima unità."""

    BLOCCHI = list("ABCDEFGHIJ")
    PARAMETRI = {
        "newBlockRepeats": 1, "linkRepeats": 1,
        "cumulativeRepeats": 1, "fullTextRepeats": 0,
    }

    def test_dalla_quarta_alla_sesta(self):
        plan = build_learning_plan(
            "poetry", self.BLOCCHI, start=3, parameters=self.PARAMETRI, end=5,
        )
        self.assertEqual(labels(plan), ["D", "E", "D+E", "F", "E+F", "D+E+F"])

    def test_senza_fine_si_arriva_in_fondo(self):
        plan = build_learning_plan(
            "poetry", self.BLOCCHI, start=7, parameters=self.PARAMETRI,
        )
        self.assertEqual(labels(plan)[-1], "H+I+J")

    def test_il_passo_full_resta_dentro_la_porzione(self):
        plan = build_learning_plan(
            "text", self.BLOCCHI, start=3,
            parameters={"newBlockRepeats": 1, "linkRepeats": 1,
                        "cumulativeRepeats": 1, "fullTextRepeats": 1},
            end=5,
        )
        self.assertEqual(plan[0]["blocks"], ["D", "E", "F"])
        self.assertEqual(plan[0]["content"], "D\nE\nF")

    def test_fine_prima_dell_inizio_non_svuota_la_sessione(self):
        plan = build_learning_plan(
            "poetry", self.BLOCCHI, start=5, parameters=self.PARAMETRI, end=2,
        )
        self.assertEqual(labels(plan), ["F"])

    def test_fine_oltre_il_testo_non_rompe(self):
        plan = build_learning_plan(
            "poetry", self.BLOCCHI, start=8, parameters=self.PARAMETRI, end=999,
        )
        self.assertEqual(labels(plan), ["I", "J", "I+J"])

    def test_vale_per_tutte_le_modalita(self):
        for modo in ("poetry", "quran", "text", "scientific", "mathematics", "language", "custom"):
            parametri = {"sequence": "FULL"} if modo == "custom" else {}
            plan = build_learning_plan(modo, self.BLOCCHI, start=2, parameters=parametri, end=4)
            usati = {indice for step in plan for indice in step["blockIndexes"]}
            self.assertTrue(usati <= {2, 3, 4}, f"{modo} esce dalla porzione: {usati}")

    def test_endpoint_accetta_la_fine(self):
        class RichiestaFinta:
            path = "/memo/piano"

            def _leggi_body(self):
                return json.dumps({
                    "mode": "poetry", "blocks": PorzioneTest.BLOCCHI,
                    "start": 3, "end": 5, "parameters": PorzioneTest.PARAMETRI,
                })

            def _scrivi_json(self, dati, stato_http=200):
                self.risultato = dati
                self.stato_http = stato_http
                return dati

        richiesta = RichiestaFinta()
        app.Handler.do_POST(richiesta)
        self.assertEqual(richiesta.stato_http, 200)
        self.assertEqual(labels(richiesta.risultato["piano"]), ["D", "E", "D+E", "F", "E+F", "D+E+F"])

    def test_interfaccia_ha_i_campi_da_e_a(self):
        for atteso in ('id="memo-da"', 'id="memo-a"', 'id="memo-tutto"',
                       "porzioneMemo", "impostaFinePorzione", "studiaTuttoIlTesto"):
            self.assertIn(atteso, app.PAGE, atteso)


class CustomModeTest(unittest.TestCase):
    def test_sequenza_scritta_dall_utente(self):
        plan = build_learning_plan(
            "custom", ["uno", "due", "tre"],
            parameters={"sequence": "FULL A×3 B×3 AB×2 C×3 BC×2 ?ABC"},
        )
        self.assertEqual(labels(plan), ["FULL", "A", "B", "A+B", "C", "B+C", "? A+B+C"])
        self.assertEqual([step["repetitions"] for step in plan], [1, 3, 3, 2, 3, 2, 1])

    def test_tipo_dedotto_dal_numero_di_unita(self):
        plan = build_learning_plan(
            "custom", ["uno", "due", "tre"], parameters={"sequence": "A A+B A+B+C FULL"},
        )
        self.assertEqual([step["type"] for step in plan], ["repeat", "link", "cumulative", "read"])

    def test_richiamo_nasconde_testo_e_spegne_audio(self):
        step = build_learning_plan("custom", ["uno", "due"], parameters={"sequence": "?AB"})[0]
        self.assertTrue(step["hideText"])
        self.assertFalse(step["audioActive"])
        self.assertTrue(step["requireUserAction"])

    def test_sequenza_vuota_non_produce_passi(self):
        self.assertEqual(build_learning_plan("custom", ["uno"], parameters={"sequence": ""}), [])

    def test_unita_inesistente_e_token_invalido_danno_errore(self):
        with self.assertRaises(ValueError):
            build_learning_plan("custom", ["uno"], parameters={"sequence": "Z"})
        with self.assertRaises(ValueError):
            build_learning_plan("custom", ["uno"], parameters={"sequence": "A!!"})

    def test_start_limita_le_unita_disponibili(self):
        with self.assertRaises(ValueError):
            build_learning_plan("custom", ["uno", "due"], start=1, parameters={"sequence": "A"})
        plan = build_learning_plan("custom", ["uno", "due"], start=1, parameters={"sequence": "FULL"})
        self.assertEqual(plan[0]["blockIndexes"], [1])


class TransitionTest(unittest.TestCase):
    def test_rinforzo_ripete_solo_la_coppia_debole(self):
        passi = build_reinforcement("poetry", ["uno", "due", "tre"], 1, 2)
        self.assertEqual(labels(passi), ["B", "C", "B+C"])
        self.assertNotIn("A", [step["label"] for step in passi])
        self.assertEqual([step["metadata"]["transition"] for step in passi], ["B->C"] * 3)

    def test_rinforzo_solo_per_le_modalita_verbatim(self):
        for mode in ("poetry", "quran", "text"):
            self.assertTrue(build_reinforcement(mode, ["uno", "due"], 0, 1))
        for mode in ("scientific", "mathematics", "language", "custom"):
            self.assertEqual(build_reinforcement(mode, ["uno", "due"], 0, 1), [])

    def test_ripetizioni_del_rinforzo_configurabili(self):
        passi = build_reinforcement(
            "text", ["uno", "due"], 0, 1,
            parameters={"reinforceRepeats": 2, "reinforceLinkRepeats": 5},
        )
        self.assertEqual([step["repetitions"] for step in passi], [2, 2, 5])

    def test_indice_fuori_intervallo_da_errore(self):
        with self.assertRaises(ValueError):
            build_reinforcement("poetry", ["uno", "due"], 0, 9)

    def test_stato_transizione_scende_a_weak_e_risale_di_un_gradino(self):
        self.assertEqual(transition_key(1, 2), "B->C")
        self.assertEqual(update_status("unknown", True), "acceptable")
        self.assertEqual(update_status("acceptable", True), "strong")
        self.assertEqual(update_status("strong", True), "strong")
        self.assertEqual(update_status("strong", False), "weak")
        self.assertEqual(update_status("weak", True), "acceptable")

    def test_endpoint_rinforzo(self):
        class RichiestaFinta:
            path = "/memo/rinforzo"

            def _leggi_body(self):
                return json.dumps({
                    "mode": "poetry", "blocks": ["uno", "due", "tre"],
                    "previous": 1, "current": 2,
                })

            def _scrivi_json(self, dati, stato_http=200):
                self.risultato = dati
                self.stato_http = stato_http
                return dati

        richiesta = RichiestaFinta()
        app.Handler.do_POST(richiesta)
        self.assertEqual(richiesta.stato_http, 200)
        self.assertEqual(labels(richiesta.risultato["passi"]), ["B", "C", "B+C"])


class InterfacciaModalitaTest(unittest.TestCase):
    def test_custom_e_presente_ovunque_nella_pagina(self):
        for atteso in (
            'data-learning-mode="custom"',
            'data-mode-settings="custom"',
            'id="memo-custom-sequence"',
            "custom: { sequence:",
            'custom: "Personalizzato"',
            "MEMO_MODI_CON_RINFORZO",
            "registraTransizioneMemo",
        ):
            self.assertIn(atteso, app.PAGE, atteso)


if __name__ == "__main__":
    unittest.main()
