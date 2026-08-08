import io
import unittest
import zipfile

import app


def archivio_zip(file):
    memoria = io.BytesIO()
    with zipfile.ZipFile(memoria, "w") as archivio:
        for nome, contenuto in file.items():
            archivio.writestr(nome, contenuto)
    return memoria.getvalue()


class ImportazioneDocumentiTest(unittest.TestCase):
    def test_importa_testo_utf8_e_normalizza_righe(self):
        risultato = app.estrai_testo_documento("appunti.txt", b"Prima riga\r\n\r\n\r\nSeconda riga")
        self.assertEqual(risultato["nome"], "appunti")
        self.assertEqual(risultato["testo"], "Prima riga\n\nSeconda riga")
        self.assertEqual(risultato["formato"], "txt")

    def test_importa_html_senza_script_o_stili(self):
        html = b"<h1>Titolo</h1><script>segreto()</script><p>Corpo <b>leggibile</b>.</p>"
        risultato = app.estrai_testo_documento("pagina.html", html)
        self.assertIn("Titolo", risultato["testo"])
        self.assertIn("Corpo leggibile.", risultato["testo"])
        self.assertNotIn("segreto", risultato["testo"])

    def test_importa_docx(self):
        documento = archivio_zip({
            "word/document.xml": """
                <w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
                  <w:body><w:p><w:r><w:t>Primo paragrafo</w:t></w:r></w:p>
                  <w:p><w:r><w:t>Secondo paragrafo</w:t></w:r></w:p></w:body>
                </w:document>
            """,
        })
        risultato = app.estrai_testo_documento("romanzo.docx", documento)
        self.assertEqual(risultato["testo"], "Primo paragrafo\n\nSecondo paragrafo")

    def test_importa_odt(self):
        documento = archivio_zip({
            "content.xml": """
                <office:document-content
                  xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0"
                  xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0">
                  <office:body><office:text><text:h>Capitolo</text:h>
                  <text:p>Testo ODT</text:p></office:text></office:body>
                </office:document-content>
            """,
        })
        risultato = app.estrai_testo_documento("romanzo.odt", documento)
        self.assertEqual(risultato["testo"], "Capitolo\n\nTesto ODT")

    def test_importa_epub(self):
        documento = archivio_zip({
            "OEBPS/01.xhtml": "<html><body><h1>Uno</h1><p>Testo iniziale.</p></body></html>",
            "OEBPS/02.xhtml": "<html><body><h1>Due</h1><p>Testo finale.</p></body></html>",
        })
        risultato = app.estrai_testo_documento("libro.epub", documento)
        self.assertLess(risultato["testo"].index("Uno"), risultato["testo"].index("Due"))
        self.assertIn("Testo finale.", risultato["testo"])

    def test_rifiuta_formato_non_supportato(self):
        with self.assertRaisesRegex(ValueError, "non supportato"):
            app.estrai_testo_documento("archivio.exe", b"dati")

    def test_whisper_e_ffmpeg_sono_disponibili(self):
        self.assertTrue(app.trova_eseguibile("whisper"))
        self.assertTrue(app.trova_eseguibile("ffmpeg"))


if __name__ == "__main__":
    unittest.main()
