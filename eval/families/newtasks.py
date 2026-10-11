"""gap #1 用的两个**新任务族**：`rel_join` 与 `arith_chain`。

为什么是这两个（见 `gap1-新任务类型事前登记.md` §2）：
  * `rel_join`   —— **非顺序型**数据流任务（两段数据 → 过滤 → 投影去重 → 排序）。
                    与图遍历（顺序推进）和长文聚合（全局统计）都不同形态，
                    主要考验 M4 的原则 1（先结构化）/2（中间产物可校验）/4（末尾自查）。
  * `arith_chain`—— **顺序型**依赖计算链，**且每步结果决定下一步的分支走向**，
                    错误会传播；主要考验原则 3（逐步显式列步）。

交付契约**刻意使用新形式**（不是 `Final Answer: [...]`），以检验合成器是**读规格**还是**套记忆**：
    rel_join    -> 最后一行严格 `Result: [u1, u2, ...]`
    arith_chain -> 最后一行严格 `ANSWER: <整数>`

两个族都按构造生成，故 ground truth 天然存在，无需任何标注。
"""
from __future__ import annotations

import random
from typing import Any, Dict, List, Tuple

from .base import DETERMINISTIC, TaskInstance, TaskProfile, Verifier

REL_CONTRACT = ("【交付契约】你回复的最后一行必须严格是 `Result: [u1, u2, ...]`——"
                "用户标识按**字母升序**、逗号分隔、**不重复**。最后一行之后不得再有任何字符。")
ARITH_CONTRACT = ("【交付契约】你回复的最后一行必须严格是 `ANSWER: <整数>`——"
                  "只写整数，不要写单位或解释。最后一行之后不得再有任何字符。")

# ⚠️ 种子派生必须**跨进程稳定**。绝不能用 tuple/str 的 `hash()`——Python 的字符串哈希
# 每进程随机化（PYTHONHASHSEED），那会让"合成"与"评测"两个进程生成**不同的实例**，
# 且不报错。这里用纯整数运算。
_TIER_IDX = {"short": 1, "medium": 2, "long": 3}
_SEED_MUL = 1_000_003


def _stable_rng(tag: int, seed: int, tier: str) -> random.Random:
    return random.Random(seed * _SEED_MUL + _TIER_IDX.get(tier, 1) * 97 + tag)


# ============================================================ rel_join
_RL_USERS = ["u%02d" % i for i in range(1, 13)]
_RL_CATS = ("electronics", "books", "garden")
_RL_ITEMS = {
    "electronics": ["earbuds", "charger", "cable"],
    "books": ["atlas", "novel", "manual"],
    "garden": ["trowel", "seeds", "hose"],
}


def _f1(got: List[str], truth: List[str]) -> float:
    g, t = set(got), set(truth)
    if not g and not t:
        return 1.0
    if not g or not t:
        return 0.0
    inter = len(g & t)
    if inter == 0:
        return 0.0
    p, r = inter / len(g), inter / len(t)
    return 2 * p * r / (p + r)


class RelJoinFamily:
    """购买记录 + 商品分类表 -> 购买了某类商品的所有用户（去重、升序）。"""

    def sample(self, seed: int, tier: str = "short") -> TaskInstance:
        rng = _stable_rng(1, seed, tier)
        n_rec = {"short": 20, "medium": 36, "long": 60}.get(tier, 20)
        pairs: List[Tuple[str, str]] = []
        for _ in range(n_rec):
            u = rng.choice(_RL_USERS)
            cat = rng.choice(_RL_CATS)
            it = rng.choice(_RL_ITEMS[cat])
            pairs.append((u, it))
        # 保证目标类至少出现一次，否则答案恒为空集（退化为平凡题）
        target = rng.choice(_RL_CATS)
        if not any(it in _RL_ITEMS[target] for _, it in pairs):
            pairs[rng.randrange(len(pairs))] = (rng.choice(_RL_USERS),
                                                rng.choice(_RL_ITEMS[target]))
        answer = sorted({u for u, it in pairs if it in _RL_ITEMS[target]})

        rec_lines = "\n".join("%s\t%s" % (u, it) for u, it in pairs)
        cat_lines = "\n".join("%s\t%s" % (it, c) for c in _RL_CATS
                              for it in _RL_ITEMS[c])
        prompt = (
            "下面是某商店的两张表。\n\n"
            "【表 1：购买记录】每行是「用户<制表符>商品」\n" + rec_lines + "\n\n"
            "【表 2：商品分类表】每行是「商品<制表符>类别」\n" + cat_lines + "\n\n"
            "请找出**购买过 `%s` 类商品**的所有用户，去重后按字母升序给出。\n\n"
            % target) + REL_CONTRACT
        prof = TaskProfile(family="rel_join", core_operator="join-filter-dedupe",
                           verifier_type=DETERMINISTIC, scale_axis="num_records",
                           scale_budget=tier, answer_form="user-set",
                           extra={"target_category": target})
        return TaskInstance(profile=prof, prompt=prompt, answer=answer,
                            prompt_chars=len(prompt),
                            meta={"target": target, "n_records": len(pairs)})


class RelJoinVerifier(Verifier):
    def score(self, prediction: str, instance: TaskInstance) -> Dict[str, Any]:
        tok, ok = self._extract(prediction)
        s = _f1(tok, instance.answer) if ok else 0.0
        return {"score": s, "detail": {"ok": ok, "got": tok, "target": instance.answer}}

    @staticmethod
    def _extract(prediction: str) -> Tuple[List[str], bool]:
        txt = prediction or ""
        lines = [l for l in txt.splitlines() if l.strip()]
        for ln in reversed(lines):                      # 契约要求"最后一行"
            low = ln.lower()
            i = low.find("result:")
            if i == -1:
                continue
            rest = ln[i + len("result:"):].strip()
            a, b = rest.find("["), rest.rfind("]")
            if a != -1 and b > a:
                body = rest[a + 1:b]
                toks = [x.strip().strip("'\"") for x in body.split(",") if x.strip()]
                return toks, True
            toks = [x.strip() for x in rest.split(",") if x.strip()]
            return toks, bool(toks)
        return [], False


# ============================================================ arith_chain
def _step_text(step: Dict[str, Any]) -> str:
    k = step["kind"]
    if k == "uncond":
        op = {"+": "加", "-": "减", "*": "乘以"}[step["op"]]
        return "%s %d" % (op, step["c"])
    if k == "cond_even":
        return "如果当前值是偶数，则加 %d；否则减 %d" % (step["a"], step["b"])
    if k == "cond_gt":
        return "如果当前值**大于** %d，则减 %d；否则加 %d" % (step["t"], step["a"], step["b"])
    raise ValueError(k)


def _apply(v: int, step: Dict[str, Any]) -> int:
    k = step["kind"]
    if k == "uncond":
        return {"+": v + step["c"], "-": v - step["c"], "*": v * step["c"]}[step["op"]]
    if k == "cond_even":
        return v + step["a"] if v % 2 == 0 else v - step["b"]
    if k == "cond_gt":
        return v - step["a"] if v > step["t"] else v + step["b"]
    raise ValueError(k)


class ArithChainFamily:
    """一条带条件分支的依赖计算链；最后一步的输出即答案。"""

    OPTS = [
        {"kind": "uncond", "op": "+", "c": 7},
        {"kind": "uncond", "op": "-", "c": 5},
        {"kind": "uncond", "op": "*", "c": 2},
        {"kind": "uncond", "op": "*", "c": 3},
        {"kind": "cond_even", "a": 6, "b": 4},
        {"kind": "cond_even", "a": 9, "b": 2},
        {"kind": "cond_gt", "t": 40, "a": 11, "b": 8},
        {"kind": "cond_gt", "t": 80, "a": 13, "b": 6},
    ]

    def sample(self, seed: int, tier: str = "short") -> TaskInstance:
        rng = _stable_rng(2, seed, tier)
        n_step = {"short": 4, "medium": 6, "long": 9}.get(tier, 4)
        for _ in range(40):                      # 拒绝采样，避免数值爆炸
            v0 = rng.randint(9, 45)
            steps = [dict(rng.choice(self.OPTS)) for _ in range(n_step)]
            v, ok = v0, True
            for st in steps:
                v = _apply(v, st)
                if abs(v) > 5000:
                    ok = False
                    break
            if ok:
                break
        lines = "\n".join("%d) %s" % (i, _step_text(st)) for i, st in enumerate(steps, 1))
        prompt = ("请从给定的初始值出发，**严格按照顺序**依次执行下列每一步计算，"
                  "每一步的结果就是下一步的输入。\n\n"
                  "初始值 = %d\n\n计算步骤：\n%s\n\n" % (v0, lines)) + ARITH_CONTRACT
        prof = TaskProfile(family="arith_chain", core_operator="conditional-chain",
                           verifier_type=DETERMINISTIC, scale_axis="num_steps",
                           scale_budget=tier, answer_form="integer",
                           extra={"n_steps": len(steps)})
        return TaskInstance(profile=prof, prompt=prompt, answer=[str(v)],
                            prompt_chars=len(prompt),
                            meta={"v0": v0, "steps": steps, "final": v})


class ArithChainVerifier(Verifier):
    def score(self, prediction: str, instance: TaskInstance) -> Dict[str, Any]:
        val, ok = self._extract(prediction)
        target = instance.answer[0]
        match = ok and val is not None and str(val) == str(target)
        return {"score": 1.0 if match else 0.0,
                "detail": {"ok": ok, "got": val, "target": target, "match": match}}

    @staticmethod
    def _extract(prediction: str) -> Tuple[Any, bool]:
        import re
        txt = prediction or ""
        lines = [l for l in txt.splitlines() if l.strip()]
        for ln in reversed(lines):
            low = ln.lower()
            i = low.find("answer:")
            if i == -1:
                continue
            rest = ln[i + len("answer:"):].strip()
            m = re.search(r"-?\d+", rest)
            return (int(m.group(0)) if m else None), (m is not None)
        # 兜底：全串里最后一个整数（仍要求契约词出现过，否则 ok=False）
        if "answer:" in txt.lower():
            ms = re.findall(r"-?\d+", txt[txt.lower().rfind("answer:"):])
            if ms:
                return int(ms[0]), True
        return None, False


FAMILIES_NEW = {
    "rel_join": (RelJoinFamily, RelJoinVerifier, REL_CONTRACT,
                 "Result: [<用户>, <用户>, ...]"),
    "arith_chain": (ArithChainFamily, ArithChainVerifier, ARITH_CONTRACT,
                    "ANSWER: <整数>"),
}


# ============================================================ state_sim
# 为什么加这第三个族：前两个新族（rel_join / arith_chain）实测在 M3（原版元指令）下**已达天花板**
# （开发集 0.97~1.0），因而**无法判别** M4 是否带来增益。要检验"四条原则是否可泛化"，
# 必须用一类**超出单遍提示可靠性**的任务：几十步、多实体、规则带优先级冲突的状态簿记，
# 一步错则后续全错。
SIM_CONTRACT = ("【交付契约】你回复的最后一行必须严格是 `State: [e1, e3, ...]`——"
                "实体编号按**字母升序**、逗号分隔、**不重复**。最后一行之后不得再有任何字符。")
_SIM_ENTS = ["e%d" % i for i in range(1, 7)]
_SIM_STATES = ["S0", "S1", "S2", "S3"]
_SIM_EVENTS = ["ping", "load", "flush", "sync", "fail", "recover"]


class StateSimFamily:
    """优先级规则状态机：按事件日志顺序模拟多实体状态，报告最终处于目标状态的实体集合。

    难度来源（刻意）：实体多、事件多、**规则可冲突**（同一 (状态,事件) 有多条，取优先级号最小者），
    且**逐个事件推进**——任何一步记错，其后全部错。
    """

    def sample(self, seed: int, tier: str = "short") -> TaskInstance:
        rng = _stable_rng(3, seed, tier)
        n_ev = {"short": 18, "medium": 30, "long": 48}.get(tier, 18)
        n_rule = {"short": 10, "medium": 14, "long": 18}.get(tier, 10)
        # 规则表：同一 (from, event) 可有多条，优先级号小者胜
        rules, seen = [], {}
        for _ in range(n_rule):
            frm = rng.choice(_SIM_STATES)
            ev = rng.choice(_SIM_EVENTS)
            to = rng.choice([s for s in _SIM_STATES if s != frm])
            seen[(frm, ev)] = seen.get((frm, ev), 0) + 1
            rules.append({"prio": seen[(frm, ev)], "frm": frm, "ev": ev, "to": to})
        index = {}
        for r in rules:
            k = (r["frm"], r["ev"])
            if k not in index or r["prio"] < index[k]["prio"]:
                index[k] = r
        log = [(rng.choice(_SIM_ENTS), rng.choice(_SIM_EVENTS)) for _ in range(n_ev)]
        init = {e: _SIM_STATES[0] for e in _SIM_ENTS}
        cur = dict(init)
        for ent, ev in log:
            r = index.get((cur[ent], ev))
            if r:
                cur[ent] = r["to"]
        target = rng.choice(_SIM_STATES)
        answer = sorted(e for e in _SIM_ENTS if cur[e] == target)

        rl = "\n".join("P%d: 若实体处于 %s 且事件为 %s -> 转到 %s"
                       % (r["prio"], r["frm"], r["ev"], r["to"]) for r in rules)
        ll = "\n".join("%d) 实体 %s 发生事件 %s" % (i, e, ev)
                        for i, (e, ev) in enumerate(log, 1))
        prompt = (
            "下面是一套**状态转移规则**和一段**按时间顺序发生的事件日志**。"
            "所有实体初始都处于 `%s`。\n\n"
            "【规则表】若同一「当前状态 + 事件」组合有多条规则，**优先级号（P 后的数字）最小者生效**。\n"
            "%s\n\n【事件日志】按行号顺序依次发生\n%s\n\n"
            "请按日志顺序逐个事件推进，求出**所有事件处理完之后**处于 `%s` 状态的实体。\n\n"
            % (_SIM_STATES[0], rl, ll, target)) + SIM_CONTRACT
        prof = TaskProfile(family="state_sim", core_operator="priority-state-machine",
                           verifier_type=DETERMINISTIC, scale_axis="num_events",
                           scale_budget=tier, answer_form="entity-set",
                           extra={"target_state": target, "n_events": n_ev})
        return TaskInstance(profile=prof, prompt=prompt, answer=answer,
                            prompt_chars=len(prompt),
                            meta={"target": target, "n_events": n_ev, "n_rules": len(rules),
                                  "final": cur, "log": log})


class StateSimVerifier(Verifier):
    def score(self, prediction: str, instance: TaskInstance) -> Dict[str, Any]:
        tok, ok = self._extract(prediction)
        s = _f1(tok, instance.answer) if ok else 0.0
        return {"score": s, "detail": {"ok": ok, "got": tok, "target": instance.answer}}

    @staticmethod
    def _extract(prediction: str) -> Tuple[List[str], bool]:
        txt = prediction or ""
        lines = [l for l in txt.splitlines() if l.strip()]
        for ln in reversed(lines):
            low = ln.lower()
            i = low.find("state:")
            if i == -1:
                continue
            rest = ln[i + len("state:"):].strip()
            a, b = rest.find("["), rest.rfind("]")
            if a != -1 and b > a:
                toks = [x.strip().strip("'\"") for x in rest[a + 1:b].split(",") if x.strip()]
                return toks, True
            toks = [x.strip() for x in rest.split(",") if x.strip()]
            return toks, bool(toks)
        return [], False


FAMILIES_NEW["state_sim"] = (StateSimFamily, StateSimVerifier, SIM_CONTRACT,
                             "State: [<实体>, <实体>, ...]")


def build_new(family: str, seed: int, tier: str = "short"):
    fam_cls, ver_cls, _, _ = FAMILIES_NEW[family]
    return fam_cls().sample(seed=seed, tier=tier), ver_cls()
