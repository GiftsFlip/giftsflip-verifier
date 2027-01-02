#!/usr/bin/env python3
"""Verify a completed Gifts Flip round offline. Python 3.9+, standard library."""
import argparse
import hashlib
import hmac
import json
import math
import re
import sys
from decimal import Decimal
from pathlib import Path


class ProofError(ValueError):
    pass


def require(condition, message):
    if not condition:
        raise ProofError(message)


def sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def display(value):
    return "".join(char for char in str(value) if char.isprintable())[:100]


def number(value, lower=0):
    require(isinstance(value, (int, str)) and re.fullmatch(r"0|[1-9][0-9]{0,19}", str(value)), "Invalid integer in round data")
    result = int(value)
    require(lower <= result <= 2**63 - 1, "Integer outside allowed range")
    return result


def cents(value):
    amount = Decimal(str(value))
    require(amount.is_finite() and amount >= 0 and amount * 100 == (amount * 100).to_integral_value(), "Invalid Flip stake")
    return int(amount * 100)


def unbiased(bits, span, digest):
    require(0 < span <= 2**bits, "Invalid ticket range")
    limit = 2**bits - 2**bits % span
    for counter in range(1_000_000):
        value = int(digest(counter)[:bits // 4], 16)
        if value < limit:
            return value % span
    raise ProofError("Draw did not converge")


def flip(r, seed):
    require(r["status"] == "finished", "Round is still open")
    algorithm = r["fairness_algorithm"]
    a, b = number(r["creator_id"], 1), number(r["joiner_id"], 1)
    require(a != b and r["creator_color"] in ("black", "red"), "Invalid participants or side")
    client, rid = r["client_seed"], number(r["id"], 1)
    values = [r["creator_total"], r["joiner_total"]]
    if algorithm == "hmac-sha256-v4":
        nonces = [r["creator_nonce"], r["joiner_nonce"]]
        require(all(re.fullmatch(r"[a-f0-9]{64}", n) for n in nonces), "Invalid participant nonce")
        require(client == f"v4:{a}:{b}:{rid}:{nonces[0]}:{nonces[1]}", "Client seed mismatch")
    elif algorithm in ("sha256-mod-v2", "sha256-mod-v3"):
        require(client == f"{a}:{b}:{rid}", "Client seed mismatch")
    elif algorithm == "sha256-mod-v1":
        parts = re.fullmatch(r"(-?\d+):(-?\d+):([1-9]\d*):(\d+)", client)
        require(parts and parts[1] != parts[2] and int(parts[3]) == rid, "Legacy client seed mismatch")
        if r.get("flip_at_ms") is not None:
            require(int(parts[4]) == r["flip_at_ms"] // 1000, "Round timestamp mismatch")
    else:
        raise ProofError("Unknown Flip algorithm")
    if algorithm in ("sha256-mod-v3", "hmac-sha256-v4"):
        left, right = map(cents, values)
        for side, expected in zip(("creator", "joiner"), (left, right)):
            gifts = sum(cents(g["value"]) for g in r[side+"_gifts"])
            require(gifts + number(r[side+"_cash_units"]) == expected, "Gift and cash total mismatch")
        total = left + right
        if algorithm == "hmac-sha256-v4" and total:
            def digest(i):
                data = f"GiftFlip:v4:{client}:{left}:{right}:{i}"
                return hmac.new(seed.encode(), data.encode(), "sha256").hexdigest()
            ticket = unbiased(256, total, digest)
        else:
            ticket = int(sha(seed+client), 16) % total if total else 0
    else:
        left, right = map(float, values)
        total = left + right
        require(math.isfinite(total) and min(left, right) >= 0, "Invalid legacy stake")
        ticket = float(int(sha(seed+client), 16)) % total if total else 0
    creator_wins = not total or ticket < left
    side, winner = ("creator", a) if creator_wins else ("joiner", b)
    color = r["creator_color"] if creator_wins else {"black":"red", "red":"black"}[r["creator_color"]]
    require(winner == r["winner_id"] and color == r["result_color"], "Recorded winner or coin side does not match")
    return [f"Ticket: {ticket} / {total}", f"Winner: {winner} ({display(r.get(side+'_username') or side)}), {color}"]


def wheel(r, seed, game):
    require(r["settled"] is True and len(r["players"]) >= 2, "Two players and a settled draw are required")
    rid, total = number(r["id"], 1), number(r["total"], 1)
    entries, weights, bet_ids, gift_ids = [], [], set(), set()
    previous_key = 2**63
    for p in r["players"]:
        key, weight = number(p["key"], 1), 0
        require(0 < key < previous_key and p["bets"] and number(p["bets"][0]["id"]) == key, "Player order mismatch")
        previous_key, previous_bet = key, 0
        for bet in p["bets"]:
            bid, cash, nonce = number(bet["id"], 1), number(bet["cash"]), bet["nonce"]
            require(bid > previous_bet and bid not in bet_ids and re.fullmatch(r"[A-Za-z0-9-]{16,64}", nonce), "Invalid bet order or nonce")
            require((cash == 0) == bool(bet["gifts"]), "Invalid bet composition")
            previous_bet = bid
            bet_ids.add(bid)
            amount = cash
            for gift in bet["gifts"]:
                gid = number(gift["id"], 1)
                require(gid not in gift_ids, "Repeated gift")
                gift_ids.add(gid)
                amount += number(gift["value"], 1)
            weight += amount
            entries.append((bid, f"{nonce}:{amount}"))
        require(weight == number(p["weight"], 1), "Player stake mismatch")
        weights.append((p, weight))
    ordered = ",".join(value for _, value in sorted(entries))
    require(ordered == r["entries"] and sum(w for _, w in weights) == total, "Ordered stakes or total mismatch")
    ticket = unbiased(64, total, lambda i: sha(f"{game}-v1|{seed}|{rid}|{ordered}|{i}"))
    require(ticket == number(r["ticket"]), "Winning ticket mismatch")
    boundary = 0
    for p, weight in weights:
        boundary += weight
        if ticket < boundary:
            require(p["key"] == r["winner_key"], "Winner mismatch")
            return [f"Ticket: {ticket} (0..{total-1})", f"Winner: {p['key']} ({display(p.get('name') or 'anonymous')})"]
    raise ProofError("Winning ticket outside bets")


PLINKO = (
    (480,260,170,130,110,90,55,90,110,130,170,260,480),
    (3200,950,390,230,90,60,25,60,90,230,390,950,3200),
    (16500,4260,890,85,60,25,0,25,60,85,890,4260,16500),
)
PLINKO_V2 = (
    (480,260,160,130,100,100,50,100,100,130,160,260,480),
    (3200,950,380,200,100,60,30,60,100,200,380,950,3200),
    (16500,3820,770,190,40,25,0,25,40,190,770,3820,16500),
)
LEGACY_PLINKO = (
    (480,290,170,120,100,90,40,90,100,120,170,290,480),
    (3200,1000,380,190,100,50,20,50,100,190,380,1000,3200),
    (16500,3800,770,190,40,10,0,10,40,190,770,3800,16500),
)


SECRET_MAX = 20
SECRET_BPS = 9500


def secret_prize(r, original, pool):
    current = number(r["setting"]) == 3
    version = "secret-v4" if current else "secret-v3" if r["return_bps"] in (9500, 9600) else "secret-v2"
    stake = original * r["return_bps"] // 10000
    prefix = f"{version}|{r['id']}|{r['seed']}|{r['nonce']}|{r['stock_hash']}|{original}|{r['cash']}"

    def pick(label, size):
        return unbiased(64, size, lambda i: sha(f"{prefix}|{label}|{i}"))

    if current:
        maximum = original * SECRET_MAX
        require(r["return_bps"] == SECRET_BPS and maximum < 2**63 and
                all((original+9)//10 <= value <= maximum for _, value in pool) and
                (not pool or any(value > original for _, value in pool)), "Invalid secret prize pool")
        stake += int(pick("rounding", 10_000) < original * SECRET_BPS % 10_000)

    budget = stake
    if any(value > original for _, value in pool):
        gid, value = pool[pick("gift", len(pool))]
        budget = stake // 2 if value > stake else stake * 2
        low, high = sorted((value, budget))
        ticket = pick("prize", high-low)
        if (high if ticket < stake-low else low) == value:
            require(number(r["target"], 1) == gid and number(r["target_price"]) == value
                    and number(r["ticket"]) == ticket, "Secret NFT mismatch")
            return f"Secret NFT #{gid}, ticket {ticket}", value

    cent = 10_000_000
    minimum = (original+9)//10 if current else (stake + 10*cent-1)//(10*cent)*cent
    maximum = original*SECRET_MAX if current else 3*stake//cent*cent
    step = cent//10 if current and minimum < cent else cent
    first, last = minimum//step, (maximum+step-1)//step
    floor, ceil = budget//step, (budget+step-1)//step
    require(floor >= first and ceil <= last, "Invalid Gram range")
    low = max(minimum, (first + pick("low", floor-first+1))*step)
    high = min(maximum, (ceil + pick("high", last-ceil+1))*step)
    ticket = pick("gram", high-low) if low != high else 0
    require(r["target"] is None and number(r["target_price"]) == 0
            and number(r["ticket"]) == ticket, "Secret Gram mismatch")
    return f"Secret Gram, ticket {ticket}", high if ticket < budget-low else low


def secret_gift(r, stake):
    stock = r.get("stock")
    require(isinstance(stock, str) and sha(stock) == r.get("stock_hash"), "Market snapshot mismatch")
    pool, low, high, equal = [], [], [], []
    for i, entry in enumerate(stock.split(",") if stock else []):
        require(re.fullmatch(r"[1-9][0-9]{0,9}:[1-9][0-9]{0,18}", entry), "Invalid market entry")
        gid, value = map(int, entry.split(":"))
        require(gid < 2**31 and value < 2**63 and (not pool or pool[-1][0] < gid), "Invalid market order or price")
        pool.append((gid, value))
        (low if value < stake else high if value > stake else equal).append(i)
    if number(r["setting"]) in (2, 3):
        return secret_prize(r, stake, pool)
    require(r["return_bps"] == 10000, "Invalid legacy secret version")
    target, price = number(r["target"], 1), number(r["target_price"], 1)
    require(low or equal, "No affordable gift")
    prefix = f"secret-v1|{r['id']}|{r['seed']}|{r['nonce']}|{r['stock_hash']}|{stake}|{r['cash']}"
    def pick(label, size):
        return unbiased(64, size, lambda i: sha(f"{prefix}|{label}|{i}"))
    i = pick("first", len(pool)) if low else equal[pick("equal", len(equal))]
    if high and pool[i][1] != stake:
        a = i if pool[i][1] < stake else low[pick("low", len(low))]
        b = i if pool[i][1] > stake else high[pick("high", len(high))]
        i = b if pick("pair", pool[b][1]-pool[a][1]) < stake-pool[a][1] else a
    require(i == number(r["ticket"]) and pool[i] == (target, price), "Secret gift mismatch")
    return f"Secret gift #{target}, index {i} of {len(pool)} offers (zero-based)", price


def solo(r, seed, game, series_hash, version):
    require(r["phase"] == "finished", "Round is still open")
    stake, setting, rid = number(r["stake"], 1), number(r["setting"]), number(r["id"], 1)
    require(number(r["cash"]) <= stake, "Cash exceeds stake")
    require(isinstance(r["nonce"], str) and re.fullmatch(r"[A-Za-z0-9_-]{1,64}" if game == "plinko" else r"[a-fA-F0-9]{64}", r["nonce"]), "Invalid client seed")
    bps = r["return_bps"]
    require(type(bps) is int, "Invalid return")
    plan, batch = r.get("auto"), r.get("batch")
    details = []
    require(not (plan and batch), "Conflicting seed formats")
    if series_hash:
        known = plan.get("commitment") if plan else batch.get("hash") if batch else None
        require(known == series_hash, "Pre-game series hash mismatch")
    if plan:
        master, rid = plan["seed"], number(plan["index"], 1)
        require(master, "Autoplay seed is pending. Download again after the series ends.")
        prefix = f"solo-auto-v{version}|{game}|{bps}" if bps == 9500 else "solo-auto-v1"
        require(sha(master) == plan["commitment"] and sha(f"{prefix}|{master}|{rid}") == seed, "Autoplay seed mismatch")
    if batch:
        require(game == "plinko" and re.fullmatch("[0-9a-f]{64}", batch["key"]) and re.fullmatch("[0-9a-f]{64}",batch["hash"]), "Invalid Plinko seed data")
        if batch["seed"] is None:
            require(not series_hash, "Series seed is pending. Rotate and download again.")
            details.append("Individual drop verified. Rotate and download again for the series check.")
        else:
            prefix = f"plinko-v{version}|{bps}" if bps == 9500 else "plinko-v1"
            require(sha(batch["seed"]) == batch["hash"] and sha(prefix+"|"+batch["seed"]+"|"+batch["key"]) == seed, "Plinko series seed mismatch")
    def draw(step, span, domain=game, key=seed):
        return unbiased(32, span, lambda i: sha(f"solo-v1|{domain}|{rid}|{key}|{r['nonce']}|{step}|{i}"))
    def sample(count, domain=game, key=seed):
        tiles = list(range(25))
        for i in range(count):
            j = i + draw(i, 25-i, domain, key)
            tiles[i], tiles[j] = tiles[j], tiles[i]
        return tiles[:count]
    if game == "upgrade":
        require(plan is None and batch is None and setting in (0, 2, 3) and 10_000_000 <= stake <= 2**63 - 1
                and type(r["return_bps"]) is int and r["return_bps"] in (9500, 9600, 10000), "Invalid Upgrade rules")
        if "stock" in r or "stock_hash" in r:
            note, payout = secret_gift(r, stake)
            details.append(note)
        else:
            target, price = number(r["target"], 1), number(r["target_price"], 1)
            require(not setting and stake < price, "Invalid Upgrade price")
            version = "upgrade-v2" if r["return_bps"] in (9500, 9600) else "upgrade-v1"
            prefix = f"{version}|{rid}|{seed}|{r['nonce']}|{target}|{price}|{stake}|{r['cash']}"
            ticket = unbiased(64, price, lambda i: sha(f"{prefix}|{i}"))
            require(ticket == number(r["ticket"]), "Upgrade ticket mismatch")
            tickets = stake * r["return_bps"] // 10000
            payout = price if ticket < tickets else 0
            details.append(f"Target #{target}, ticket {ticket}, winning range 0..{tickets-1}")
    elif game == "plinko":
        require(setting < 3 and bps in (9500, 10000), "Invalid Plinko risk or return")
        path = [draw(i, 2) for i in range(12)]
        require(path == r["path"], "Ball path mismatch")
        pocket = sum(path)
        table = LEGACY_PLINKO if bps == 10000 else PLINKO_V2 if version == 2 else PLINKO
        payout = stake * table[setting][pocket] // 100
        details.append(f"Pocket: {pocket+1} / 13")
    else:
        require(1 <= setting <= 24 and bps in (9500, 9600), "Invalid Mines rules")
        mines, opened = sample(setting), r["opened"]
        require(mines == r["mines"] and opened and len(set(opened)) == len(opened) and
                all(type(c) is int and 0 <= c < 25 for c in opened) and not set(opened[:-1]).intersection(mines), "Minefield or opened tiles mismatch")
        if plan:
            count, picks = number(plan["random_count"]), plan["cells"]
            if count:
                require(not picks and count <= 25-setting, "Invalid random tile selection")
                picks = sample(count,"auto-cells","")
            require(0 < len(picks) <= 25-setting and len(set(picks)) == len(picks) and
                    all(type(c) is int and 0 <= c < 25 for c in picks), "Invalid autoplay tiles")
            hit = next((i+1 for i,c in enumerate(picks) if c in mines),len(picks))
            require(picks[:hit] == opened, "Autoplay tile order mismatch")
        count = len(opened)
        paths, safe = math.comb(25, count), math.comb(25-setting, count)
        if opened[-1] in mines:
            payout = 0
        elif bps == 9500:
            payout = stake * paths * bps // (safe * 10000)
        else:
            payout = stake * (paths * 96 // safe) // 100
        details.append("Mines (1..25): "+", ".join(str(c+1) for c in mines))
    require(payout == number(r["payout"]), "Payout mismatch")
    return details + [f"Payout: {Decimal(payout)/1_000_000_000:f} Gram"]


def case_result(r, seed):
    def compact(data):
        return json.dumps(data, ensure_ascii=False, separators=(",", ":"))

    def valid_hash(h):
        return isinstance(h, str) and re.fullmatch(r"[a-f0-9]{64}", h)

    def validate(key, q):
        require(isinstance(key, str) and key and valid_hash(q["hash"]), "Invalid case")
        price, pool = q["price"], q["prizes"]
        require(isinstance(price, str) and 1 <= len(pool) <= 100, "Invalid quote")
        number(price)
        payload = compact({"hash": "", "price": price, "prizes": pool})
        require(sha(key + ":" + payload) == q["hash"], "Case quote changed")
        ends, total = [], 0
        for name, model, nano, weight in pool:
            require(all(isinstance(x, str) for x in (name, model, nano, weight)), "Invalid prize")
            empty = key == "daily" and price == "0" and not name and not model
            number(nano, 0 if empty else 1)
            require(re.fullmatch(r"0|[1-9][0-9]{0,299}", weight), "Invalid weight")
            total += int(weight)
            ends.append((total, {"name": name, "model": model, "nano": nano}))
        require(total > 0, "Empty prize pool")
        return total, ends

    def ticket(label, span):
        blocks = (span.bit_length() + 255) // 256
        width = 1 << (256 * blocks)
        limit = width - width % span
        index = 0
        while True:
            value = 0
            for _ in range(blocks):
                value = (value << 256) + int(sha(f"{root}|{label}|{index}"), 16)
                index += 1
            if value < limit:
                return value % span

    def prize(index, table):
        total, ends = table
        n = ticket(index, total)
        return next(item for end, item in ends if end > n)

    rid = number(r["id"], 1)
    require(type(r["id"]) is int and r["algorithm"] == "case-v1" and valid_hash(seed), "Invalid case version")
    if r["game"] == "case":
        key, amount, q = r["case_id"], r["quantity"], r["quote"]
        require(type(amount) is int and 1 <= amount <= 5 and valid_hash(r["client"]), "Invalid opening")
        table = validate(key, q)
        require(str(amount * int(q["price"])) == r["cost"], "Opening price mismatch")
        context = ["case", rid, key, amount, q["hash"], r["client"]]
        root = sha(f"case-v1|{seed}|{compact(context)}")
        prizes = [prize(i, table) for i in range(amount)]
        require(prizes == r["prizes"], "Prize mismatch")
        return [f"Case {key}, {amount} verified prize(s)", "Total in nanoGram: " + str(sum(int(p["nano"]) for p in prizes))]

    mode, rule, teams, seats = r["mode"], r["rule"], r["teams"], r["seats"]
    clients, rounds, catalog, out = r["clients"], r["rounds"], r["catalog"], r["outcome"]
    require(type(seats) is int and 2 <= seats <= 4 and type(teams) is bool and (not teams or seats == 4), "Invalid seats")
    require(mode in ("classic", "reverse", "shared") and rule in ("normal", "last", "jackpot")
            and (mode == "classic" or rule == "normal"), "Invalid rules")
    require(len(clients) == seats and all(valid_hash(c) and type(b) is bool for c,b in clients)
            and not clients[0][1], "Invalid participants")
    require(1 <= len(rounds) <= 50 and set(rounds) == set(catalog), "Invalid case list")
    tables = {k: validate(k, q) for k,q in catalog.items()}
    require(str(sum(number(catalog[k]["price"], 1) for k in rounds)) == r["cost"], "Entry price mismatch")
    context = ["battle", rid, mode, rule, teams, rounds, [catalog[k]["hash"] for k in rounds], clients]
    root = sha(f"case-v1|{seed}|{compact(context)}")
    draws = [[prize(i*seats+j, tables[k]) for j in range(seats)] for i,k in enumerate(rounds)]
    require(draws == out["draws"], "Battle prize mismatch")
    total = sum(int(p["nano"]) for row in draws for p in row)
    require(str(total) == out["total"], "Total mismatch")
    width = 2 if teams else 1
    scores = [0] * (seats // width)
    for row in (draws[-1:] if rule == "last" else draws):
        for i,p in enumerate(row):
            scores[i // width] += int(p["nano"])
    if mode == "shared":
        winners = list(range(seats))
    else:
        if rule == "jackpot":
            n = ticket("jackpot", total)
            for winner, score in enumerate(scores):
                if n < score:
                    break
                n -= score
        else:
            best = (min if mode == "reverse" else max)(scores)
            tied = [i for i,v in enumerate(scores) if v == best]
            winner = tied[ticket("tie", len(tied))]
        winners = list(range(width * winner, width * (winner + 1)))
    require(all(type(i) is int for i in out["winners"]) and out["winners"] == winners, "Wrong winners")
    amount, remainder = divmod(total, len(winners))
    awards = ["0"] * seats
    for i, seat in enumerate(winners):
        awards[seat] = str(amount + int(i < remainder))
    require(r["awards"] == awards, "Award mismatch")
    return [f"{len(rounds)} rounds, {seats} seats", "Winning seats: " + ", ".join(str(i+1) for i in winners),
            "Awards in nanoGram: " + ", ".join(awards)]


def verify(r, seed, commitment, series_hash=None):
    # v2 numbers are per game. Only the original draw ID goes into the
    # published algorithms. Keep the public ID in the caller's document.
    if "proof_version" in r or "draw_id" in r:
        require(type(r.get("proof_version")) is int and r["proof_version"] == 2,
                "Unsupported proof format")
        require(all(type(r.get(k)) is int and 0 < r[k] <= 2**31 - 1
                    for k in ("id", "game_no", "draw_id")) and r["id"] == r["game_no"],
                "Invalid round number or draw ID")
        r = dict(r, id=r["draw_id"])
    game = r.get("game") or r.get("mode")
    if game in ("case", "battle"):
        require(not series_hash and r["seed"] == seed and r["commitment"] == commitment.lower()
                and sha(f"case-v1|{game}|{seed}") == r["commitment"], "Case seed or commitment mismatch")
        return case_result(r, seed)
    require(game in ("flip","roll","arena","plinko","mines","crash","upgrade"), "Unknown game or old stake summary. Download a new round file.")
    committed = seed
    if game == "crash" and r.get("algorithm") in ("crash-v2", "crash-v3", "crash-v4"):
        committed = r["algorithm"] + "|" + seed
    if game == "upgrade":
        if number(r["setting"]) == 3:
            seed_bps = r.get("seed_bps")
            require(type(seed_bps) is int and seed_bps in (9500, 9600, 10000, 13000), "Invalid seed rate")
        else:
            require(r.get("seed_bps") is None, "Unexpected seed rate")
            seed_bps = r.get("return_bps")
        if seed_bps != 10000:
            committed = f"upgrade-v2|{seed_bps}|" + seed
    version = r.get("plinko_version", 2)
    if "plinko_version" in r:
        require(game == "plinko" and type(version) is int and (r.get("return_bps"), version) == (9500, 3), "Invalid Plinko version")
    if game in ("mines", "plinko") and r.get("return_bps") == 9500:
        committed = f"solo-v{version}|{game}|{r['return_bps']}|" + seed
    require(re.fullmatch(r"[0-9a-fA-F]{64}",commitment) and sha(committed) == commitment.lower(), "Seed does not match Hash")
    solo_game = game in ("plinko","mines","upgrade")
    require(r.get("server_seed" if game=="flip" else "seed") == seed and
            r.get("server_seed_hash" if game=="flip" else "commitment" if solo_game or game=="crash" else "hash") == commitment.lower(), "File does not match the supplied Seed and Hash")
    if solo_game:
        return solo(r,seed,game,series_hash,version)
    require(not series_hash,"Series hashes apply to solo games")
    if game == "crash":
        rid, version, raw = number(r["id"],1), r.get("algorithm"), r["result"]
        require(version in ("crash-v1", "crash-v2", "crash-v3", "crash-v4") and re.fullmatch(r"[a-f0-9]{64}", seed)
                and type(r["id"]) is int and rid <= 2**31 - 1, "Invalid Crash round")
        require((type(raw) is int and 100 <= raw < 2**53)
                or (isinstance(raw,str) and re.fullmatch(r"[1-9][0-9]+",raw) and int(raw) >= 2**53),
                "Invalid Crash multiplier")
        result = int(raw)
        legacy = version == "crash-v1"
        require(not legacy or result <= 100000, "Invalid legacy Crash multiplier")
        rate = {"crash-v4": 95, "crash-v3": 96}.get(version, 100)
        def reached(target):
            if target == 100 and rate == 100:
                return True
            i, remainder = 0, rate
            while True:
                sample = int(sha(f"{version}|{seed}|{rid}|{i}")[:16],16)
                digit, remainder = divmod(remainder << 64,target)
                if sample != digit:
                    return sample < digit
                if remainder == 0:
                    return False
                i += 1
        if rate < 100:
            require(type(r.get("instant")) is bool, "Missing launch outcome")
            if r["instant"]:
                require(result == 100 and not reached(100), "Incorrect instant crash")
                return ["Crash at launch (1.00x), no cashout"]
        else:
            require("instant" not in r, "Unexpected launch outcome")
        require(reached(result) and ((legacy and result == 100000) or not reached(result+1)), "Crash multiplier mismatch")
        return [f"Final multiplier: {result//100}.{result%100:02d}x"]
    return flip(r,seed) if game=="flip" else wheel(r,seed,game)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", required=True, help="revealed server seed for the round")
    parser.add_argument("--hash", required=True, help="SHA-256 commitment saved before the result")
    parser.add_argument("--bets", required=True, type=Path, help="round JSON downloaded from the mini app")
    parser.add_argument("--series-hash", help="optional pre-game Plinko or autoplay series commitment")
    args = parser.parse_args()
    try:
        with args.bets.open(encoding="utf-8-sig") as file:
            data = json.load(file, parse_float=Decimal)
        lines = verify(data,args.seed,args.hash,args.series_hash)
        print(f"OK | {data.get('game') or data['mode']} #{data['id']}")
        print(*lines, sep="\n")
        return 0
    except (ValueError, KeyError, IndexError, TypeError, ArithmeticError, AttributeError, OSError) as exc:
        print(f"FAIL | {display(exc)}",file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
