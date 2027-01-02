<p align="center">
  <img src="assets/cover-en.svg" alt="Gifts Flip · Round verifier" width="100%">
</p>

<p align="center">
  <a href="README.md">Русский</a> · <strong>English</strong>
</p>

<p align="center">
  <a href="https://raw.githubusercontent.com/GiftsFlip/giftsflip-verifier/main/verify.py"><strong>Download verify.py</strong></a>　·　<a href="examples">Examples</a>　·　<a href="https://t.me/giftsflip_game?startapp">Open Gifts Flip</a>
</p>

`verify.py` recalculates a round from the file you download in Gifts Flip. It runs offline on your device with Python 3.9 or later. It needs no additional packages, Telegram login or wallet access.

## Check a round

1. **Before you know the result**, open **Fair play** and save the server seed hash. You’ll use it for comparison.
2. **After the round ends**, choose **Download file**. Save the `.json` file and [verify.py](https://raw.githubusercontent.com/GiftsFlip/giftsflip-verifier/main/verify.py) in the same folder.
3. Choose **Verify on your computer** → **Copy command**. Check that the value after `--hash` matches the hash you saved earlier and that the name after `--bets` matches your file.
4. Open a terminal in that folder, paste the command and press Enter. If you normally start Python with `py` or `python3`, replace the first word of the command.

| Output | What it means |
| --- | --- |
| **`OK`** | The revealed seed matches the supplied hash and the script reproduced the result in the file. |
| **`FAIL`** | The check failed. Read the error and check the round number, filename, seed and hash. If it persists, keep the original file and contact [support](https://t.me/giftsflip_support). |

> If you first saw the hash after the game, you can reproduce the calculation, but the script can’t establish which hash was published beforehand. Check your transaction history for payments and gift deliveries. Keep any personal information in the JSON file private.

**Round numbers.** Each game has its own numbering. In new files, `id` and `game_no` match the number on the card. The script uses the original `draw_id` to reproduce the draw and prints the number from the card. The display number is not part of the outcome calculation. Older files still use `id` for verification.

## What the script checks

| Game | Checks |
| --- | --- |
| Flip | Stakes, winning ticket, coin colour and winner |
| Roll and Arena | Bet order, weights, ticket and winner |
| Cases and Case Battle | Draws against the prize table and reward distribution in battles |
| Mines | Mine locations, opened tiles and payout |
| Plinko | Ball path, final pocket and payout |
| Upgrade | Ticket and upgrade outcome. For a secret prize, the verifier checks the price list, gift or Gram draw, and payout. |
| Crash | Final round multiplier |

<details>
<summary><strong>Check a Plinko or autoplay series</strong></summary>

Save the series hash in advance. Append `--series-hash` to the command, followed by a space and the saved series hash. Keep the individual round hash in `--hash`.

For autoplay, wait for the series to end and download the file again. If the Plinko series seed is still hidden, rotate the seed in the game and download a fresh copy.

</details>

<details>
<summary><strong>Try a sample round</strong></summary>

[Download the repository ZIP](https://github.com/GiftsFlip/giftsflip-verifier/archive/refs/heads/main.zip), extract it and open a terminal in the folder containing `verify.py`. Run this command to check a sample Crash round.

```sh
python verify.py --seed 0000000000000000000000000000000000000000000000000000000000000000 --hash eb5f946b1b6bce3b3222381ddffa6a21724e71b0ec8046d400acf01de7eaf4b1 --bets examples/crash.json
```

Expected output

```text
OK | crash #1
Final multiplier: 1.12x
```

Run `python test_verify.py` to check all nine examples. The tests verify each original file, then check that the script rejects a changed result and an incorrect hash.

</details>
