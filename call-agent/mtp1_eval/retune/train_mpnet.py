"""MPNet encoder baseline (mirrors the project's Text-Analyzer model) on the
shared split. all-mpnet-base-v2 + 3 heads: nature (classify), count (regress),
vehicles (multi-label). Full end-to-end fine-tune, then eval on held-out test.
"""
from __future__ import annotations
import json, time
from pathlib import Path
import torch, torch.nn as nn
from torch.utils.data import Dataset, DataLoader
from transformers import AutoTokenizer, AutoModel

HERE = Path(__file__).resolve().parent
BASE = "sentence-transformers/all-mpnet-base-v2"
DEV = "mps" if torch.backends.mps.is_available() else "cpu"
EPOCHS, BS, LR = 8, 16, 2e-5


def load(split):
    return [json.loads(l) for l in (HERE / f"{split}.jsonl").read_text().splitlines() if l]


LAB = json.loads((HERE / "labels.json").read_text())
NAT2ID = LAB["nature2id"]; ID2NAT = {v: k for k, v in NAT2ID.items()}
VEH = LAB["veh_vocab"]; VEH2ID = {v: i for i, v in enumerate(VEH)}
nN, nV = len(NAT2ID), len(VEH)


class DS(Dataset):
    def __init__(self, rows, tok):
        self.rows, self.tok = rows, tok

    def __len__(self): return len(self.rows)

    def __getitem__(self, i):
        r = self.rows[i]
        enc = self.tok(r["desc"], truncation=True, max_length=128,
                       padding="max_length", return_tensors="pt")
        veh = torch.zeros(nV)
        for v in r["vehicles"]:
            if v in VEH2ID: veh[VEH2ID[v]] = 1.0
        return (enc["input_ids"][0], enc["attention_mask"][0],
                torch.tensor(NAT2ID.get(r["nature"], -100)),
                torch.tensor(float(r["count"])), veh)


class Model(nn.Module):
    def __init__(self):
        super().__init__()
        self.enc = AutoModel.from_pretrained(BASE)
        h = self.enc.config.hidden_size
        self.nat = nn.Linear(h, nN)
        self.cnt = nn.Linear(h, 1)
        self.veh = nn.Linear(h, nV)

    def forward(self, ids, mask):
        out = self.enc(input_ids=ids, attention_mask=mask).last_hidden_state
        m = mask.unsqueeze(-1).float()
        pooled = (out * m).sum(1) / m.sum(1).clamp(min=1e-9)   # mean-pool
        return self.nat(pooled), self.cnt(pooled).squeeze(-1), self.veh(pooled)


def macro_f1(y_true, y_pred):
    labs = set(y_true)
    fs = []
    for c in labs:
        tp = sum(t == c and p == c for t, p in zip(y_true, y_pred))
        fp = sum(t != c and p == c for t, p in zip(y_true, y_pred))
        fn = sum(t == c and p != c for t, p in zip(y_true, y_pred))
        prec = tp / (tp + fp) if tp + fp else 0.0
        rec = tp / (tp + fn) if tp + fn else 0.0
        fs.append(2 * prec * rec / (prec + rec) if prec + rec else 0.0)
    return sum(fs) / len(fs) if fs else 0.0


def main():
    tok = AutoTokenizer.from_pretrained(BASE)
    tr, te = load("train"), load("test")
    dl = DataLoader(DS(tr, tok), batch_size=BS, shuffle=True)
    model = Model().to(DEV)
    opt = torch.optim.AdamW(model.parameters(), lr=LR)
    ce, mse, bce = nn.CrossEntropyLoss(ignore_index=-100), nn.MSELoss(), nn.BCEWithLogitsLoss()

    t0 = time.time()
    for ep in range(EPOCHS):
        model.train(); tot = 0.0
        for ids, mask, nat, cnt, veh in dl:
            ids, mask, nat, cnt, veh = (x.to(DEV) for x in (ids, mask, nat, cnt, veh))
            pn, pc, pv = model(ids, mask)
            loss = ce(pn, nat) + 0.3 * mse(pc, cnt) + bce(pv, veh)
            opt.zero_grad(); loss.backward(); opt.step()
            tot += loss.item()
        print(f"  epoch {ep+1}/{EPOCHS}  loss {tot/len(dl):.3f}  ({time.time()-t0:.0f}s)")

    # ---- eval on held-out test ----
    model.eval()
    yt_nat, yp_nat, ct_true, ct_pred = [], [], [], []
    veh_tp = veh_fp = veh_fn = 0
    with torch.no_grad():
        for r in te:
            enc = tok(r["desc"], truncation=True, max_length=128,
                      padding="max_length", return_tensors="pt")
            pn, pc, pv = model(enc["input_ids"].to(DEV), enc["attention_mask"].to(DEV))
            yp_nat.append(ID2NAT[int(pn.argmax())]); yt_nat.append(r["nature"])
            ct_pred.append(round(float(pc.item()))); ct_true.append(r["count"])
            # ~93% of rows have exactly one code -> predict top-1 (plus any
            # confidently-positive extras) rather than a fixed >0 threshold.
            pset = {VEH[int(pv[0].argmax())]} | {VEH[i] for i in range(nV) if pv[0, i].item() > 1.0}
            tset = set(r["vehicles"])
            veh_tp += len(pset & tset); veh_fp += len(pset - tset); veh_fn += len(tset - pset)

    nat_acc = sum(a == b for a, b in zip(yt_nat, yp_nat)) / len(te)
    nat_f1 = macro_f1(yt_nat, yp_nat)
    cnt_acc = sum(a == b for a, b in zip(ct_true, ct_pred)) / len(te)
    cnt_mae = sum(abs(a - b) for a, b in zip(ct_true, ct_pred)) / len(te)
    vp = veh_tp / (veh_tp + veh_fp) if veh_tp + veh_fp else 0.0
    vr = veh_tp / (veh_tp + veh_fn) if veh_tp + veh_fn else 0.0
    veh_f1 = 2 * vp * vr / (vp + vr) if vp + vr else 0.0

    metrics = {"model": "mpnet-all-mpnet-base-v2 (3-head, full FT)", "n_test": len(te),
               "nature_acc": round(nat_acc, 3), "nature_macro_f1": round(nat_f1, 3),
               "count_acc": round(cnt_acc, 3), "count_mae": round(cnt_mae, 3),
               "vehicles_micro_f1": round(veh_f1, 3), "train_secs": round(time.time() - t0)}
    (HERE / "mpnet_metrics.json").write_text(json.dumps(metrics, indent=2))
    print("\nMPNET HELD-OUT:", json.dumps(metrics))


if __name__ == "__main__":
    main()
