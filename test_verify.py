"""Exercise the same CLI that a player uses, with synthetic examples only."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
SAMPLES = ROOT / "examples"
GAMES = ("arena", "battle", "case", "crash", "flip", "mines", "plinko", "roll", "upgrade", "upgrade-secret", "upgrade-gift")


def change_result(data):
    game = data["game"]
    if game == "flip":
        data["winner_id"] = data["joiner_id"]
    elif game in ("arena", "roll"):
        data["winner_key"] = next(p["key"] for p in data["players"] if p["key"] != data["winner_key"])
    elif game == "crash":
        data["result"] += 1
    elif game == "case":
        data["prizes"][0]["name"] = "Changed"
    elif game == "battle":
        data["awards"][0] = str(int(data["awards"][0]) + 1)
    else:
        data["payout"] = str(int(data["payout"]) + 1)


class RoundTests(unittest.TestCase):
    def check_cli(self, sample, variant):
        with self.subTest(sample=sample, variant=variant):
            data = json.loads((SAMPLES / (sample + ".json")).read_text(encoding="utf-8"))
            seed = data.get("server_seed") or data["seed"]
            saved = data.get("server_seed_hash") or data.get("commitment") or data["hash"]
            if variant.startswith("numbered"):
                data.update(proof_version=2, draw_id=data["id"], id=2, game_no=2)
            if variant == "numbered mismatch":
                data["game_no"] = 3
            if variant == "numbered no draw":
                del data["draw_id"]
            if variant.endswith("different hash"):
                saved = ("0" if saved[0] != "0" else "1") + saved[1:]
            elif variant.endswith("different result"):
                change_result(data)
            with tempfile.TemporaryDirectory() as folder:
                path = Path(folder) / "round.json"
                path.write_text(json.dumps(data), encoding="utf-8")
                result = subprocess.run(
                    [sys.executable, str(ROOT / "verify.py"), "--seed", seed,
                     "--hash", saved, "--bets", str(path)],
                    capture_output=True, text=True, timeout=10,
                )
            if variant in ("original", "numbered"):
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn(f"OK | {data['game']} #{data['id']}", result.stdout)
            else:
                self.assertEqual(result.returncode, 1, result.stdout)
                self.assertTrue(result.stderr.startswith("FAIL | "), result.stderr)

    def test_examples(self):
        for name in GAMES:
            for variant in ("original", "different result", "different hash", "numbered",
                            "numbered different result", "numbered different hash",
                            "numbered mismatch", "numbered no draw"):
                self.check_cli(name, variant)


if __name__ == "__main__":
    unittest.main()
