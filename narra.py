#!/usr/bin/env python3
"""Legge un file di testo italiano e lo narra in un mp3 con edge-tts."""
import argparse
import asyncio
import re
import edge_tts

SIMBOLI_NON_LEGGIBILI = re.compile(r"[#*_`~^]+")


async def main():
    p = argparse.ArgumentParser(description="Trasforma un file di testo in un mp3 narrato.")
    p.add_argument("input", help="file di testo di input (.txt)")
    p.add_argument("output", help="file audio di output (.mp3)")
    p.add_argument("--voce", default="it-IT-IsabellaNeural", help="voce edge-tts (default: it-IT-IsabellaNeural)")
    args = p.parse_args()

    with open(args.input, encoding="utf-8") as f:
        testo = SIMBOLI_NON_LEGGIBILI.sub(" ", f.read())

    await edge_tts.Communicate(testo, args.voce).save(args.output)
    print(f"Fatto: {args.output}")


if __name__ == "__main__":
    asyncio.run(main())
