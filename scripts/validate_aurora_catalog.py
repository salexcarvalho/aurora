#!/usr/bin/env python3
"""Valida o catalogo versionado da Aurora (config/aurora-catalog).

Dependencias: stdlib + pyyaml. Se `jsonschema` estiver instalado, valida tambem
contra os JSON Schemas (schema/*.json); caso contrario usa a checagem estrutural
embutida, equivalente. Uso:
    python3 scripts/validate_aurora_catalog.py [--catalog DIR] [--strict]
Saida: exit 0 ok (com avisos); exit 1 em erro. --strict exige squads.yaml/policies.yaml.
Formato esperado de squads.yaml: chave `squads` (lista) com `id`, `members` (ids de
capacidades, strings ou dicts com `capability`/`id`), `input_policy`, `output_policy` e
`contexts` (lista; padrao ["generic","project"]); `restricted_extensions` opcional
({activation: corp_project_only, members: [...]}) abriga capacidades restricted_corp fora de `members`. policies.yaml: `context_policy` e
`model_policy` (tier -> modelo, string ou dict com `model`, opcionalmente sob `tiers`).
"""
import argparse
import json
import os
import re
import sys
from collections import Counter

try:
    import yaml
except ImportError:  # pragma: no cover
    sys.exit("pyyaml e necessario (pip install pyyaml)")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_CATALOG = os.path.join(ROOT, "config", "aurora-catalog")

K_MECHANICAL = "mechanical"
K_SOURCE = "source"
K_CONTEXT_CLASS = "context_class"
K_MODEL_TIER = "model_tier"
K_HUMAN_GATE = "human_gate"
K_STATUS = "status"
K_DUPLICATES_OF = "duplicates_of"
K_MERGED_FROM = "merged_from"
K_CONTEXTS = "contexts"
K_ENVIRONMENTS = "environments"
K_BLOCKED_ENVIRONMENTS = "blocked_environments"
K_REQUIRES_AUTHORIZED_SCOPE = "requires_authorized_scope"
K_INCLUDES = "includes"
K_GROUP = "group"
K_OFFENSIVE = "offensive"
K_EXTERNAL_SIDE_EFFECTS = "external_side_effects"
K_LEVEL = "level"
K_NOTES = "notes"

KINDS = {"agent", "skill", "flow", "command", "workflow", "worker", "module", "integration", "dashboard", "squad"}
GROUPS = {"orion": "orion", "architecture": "arch", "qa_squad": "qa", "postcraft": "pc", "squads100": "sq", "corp": "corp"}
LEVELS = {"low", "medium", "high", "critical"}
NETWORK = {"none", "read", "write", "undeclared"}
FS = {"none", "read", "write"}
SIDE = {"none", "reversible", "irreversible"}
CONTEXTS = {"generic", "project", "corp_restricted"}
CTX_CLASS = {"generic_reusable", "restricted_corp", "project_bound"}
TIERS = {"orchestrator", "subagent", K_MECHANICAL}
GATES = {"none", "before_write", "before_publish", "always"}
STATUS = {"ready", "needs_adaptation", "draft", "out_of_scope", "duplicate"}
REQ_SQUADS = ["architecture", "qa", "engineering", "content", "operations", "research-decision"]
MODELS = {"orchestrator": "claude-opus-5-5", "subagent": "claude-sonnet-5-5", K_MECHANICAL: "claude-haiku-5-5"}
ID_RE = re.compile(r"^(orion|arch|qa|pc|sq|corp)(-[a-z0-9]+)+$")
ENV_RE = re.compile(r"^[a-z][a-z0-9_-]*$")
ABS_PATH_RE = re.compile(r"(/home/|/Users/|(?<![A-Za-z])[A-Za-z]:[\\/]|(?<![\w.])~/)")
SECRET_RE = re.compile(r"(?i)(password|token|secret|api[_-]?key)\s*[:=]\s*\S{8,}")
BAD_PATH_RE = re.compile(r"^(/|~|[A-Za-z]:[\\/])|/home/|/Users/")

CAP_FIELDS = {"id", "name", "kind", "source", "role", "inputs", "outputs", "risk", "permissions", "allowed_scope", "context_class",
              "model_tier", "human_gate", "adaptation", K_STATUS, "duplicates_of", K_MERGED_FROM}
SCOPE_FIELDS = {"contexts", "environments", "blocked_environments", "requires_authorized_scope"}
HIGH_LEVELS = ("high", "critical")
ST_DUP = "duplicate"
INACTIVE = (ST_DUP, "out_of_scope")
CTX_MTL = "corp_restricted"
CTX_RESTRICTED = "restricted_corp"
SQUADS_KEY = "squads_file"
POLICIES_KEY = "policies_file"


def is_str(x):
    return isinstance(x, str) and x.strip() != ""


def str_list(x, min_items=0):
    return isinstance(x, list) and len(x) >= min_items and all(is_str(i) for i in x)


def _check_keys(c, where):
    """Campos obrigatorios/desconhecidos de uma capacidade."""
    e = [f"{where}: campo obrigatorio ausente '{k}'" for k in sorted(CAP_FIELDS - {K_DUPLICATES_OF, K_MERGED_FROM}) if k not in c]
    e += [f"{where}: campo desconhecido '{k}'" for k in sorted(set(c) - CAP_FIELDS)]
    return e


def _check_source(s, w):
    if not isinstance(s, dict) or set(s) != {K_GROUP, "path", "canonical"}:
        return [f"{w}: source deve ter exatamente group/path/canonical"]
    e = []
    if s[K_GROUP] not in GROUPS:
        e.append(f"{w}: source.group invalido")
    if not is_str(s["path"]) or BAD_PATH_RE.search(s["path"]):
        e.append(f"{w}: source.path vazio ou absoluto")
    if not isinstance(s["canonical"], bool):
        e.append(f"{w}: source.canonical deve ser bool")
    return e


def _check_risk(r, w):
    """Retorna (erros, risk normalizado)."""
    if not isinstance(r, dict) or r.get(K_LEVEL) not in LEVELS or not is_str(r.get(K_NOTES)) or set(r) - {K_LEVEL, K_NOTES, K_OFFENSIVE}:
        return [f"{w}: risk invalido (level/notes/offensive)"], {K_LEVEL: None}
    if K_OFFENSIVE in r and not isinstance(r[K_OFFENSIVE], bool):
        return [f"{w}: risk.offensive deve ser bool"], r
    return [], r


def _check_permissions(p, w):
    """Retorna (erros, permissions normalizado)."""
    if not isinstance(p, dict) or set(p) != {"tools", "network", "filesystem", K_EXTERNAL_SIDE_EFFECTS}:
        return [f"{w}: permissions deve ter tools/network/filesystem/external_side_effects"], {}
    e = []
    if not str_list(p["tools"], 1):
        e.append(f"{w}: permissions.tools invalido")
    for key, enum in (("network", NETWORK), ("filesystem", FS), (K_EXTERNAL_SIDE_EFFECTS, SIDE)):
        if p[key] not in enum:
            e.append(f"{w}: permissions.{key} invalido")
    return e, p


def _env_list_ok(v):
    return isinstance(v, list) and all(isinstance(i, str) and ENV_RE.match(i) for i in v)


def _check_scope(sc, w):
    """Retorna (erros, scope normalizado)."""
    if not isinstance(sc, dict) or set(sc) - SCOPE_FIELDS or not {K_CONTEXTS, K_ENVIRONMENTS} <= set(sc):
        return [f"{w}: allowed_scope invalido"], {K_CONTEXTS: []}
    e = []
    ctxs = sc[K_CONTEXTS]
    if not (isinstance(ctxs, list) and ctxs and set(ctxs) <= CONTEXTS and len(set(ctxs)) == len(ctxs)):
        e.append(f"{w}: allowed_scope.contexts invalido")
    for k in (K_ENVIRONMENTS, K_BLOCKED_ENVIRONMENTS):
        if not _env_list_ok(sc.get(k, [])):
            e.append(f"{w}: allowed_scope.{k} invalido")
    if K_REQUIRES_AUTHORIZED_SCOPE in sc and not isinstance(sc[K_REQUIRES_AUTHORIZED_SCOPE], bool):
        e.append(f"{w}: requires_authorized_scope deve ser bool")
    if set(sc.get(K_ENVIRONMENTS, [])) & set(sc.get(K_BLOCKED_ENVIRONMENTS, [])):
        e.append(f"{w}: ambiente ao mesmo tempo permitido e bloqueado")
    return e, sc


def _check_adaptation(a, w):
    if not isinstance(a, dict) or set(a) != {"needed", K_NOTES} or not isinstance(a["needed"], bool) or not is_str(a[K_NOTES]):
        return [f"{w}: adaptation invalido (needed bool + notes)"]
    return []


def _check_misc(c, w):
    e = []
    if not (is_str(c["id"]) and ID_RE.match(c["id"])):
        e.append(f"{w}: id invalido (kebab com prefixo de grupo)")
    if not is_str(c["name"]):
        e.append(f"{w}: name vazio")
    if c["kind"] not in KINDS:
        e.append(f"{w}: kind invalido '{c['kind']}'")
    if not is_str(c["role"]) or len(c["role"]) > 300:
        e.append(f"{w}: role vazio ou >300 chars")
    for k in ("inputs", "outputs"):
        if not str_list(c[k], 1):
            e.append(f"{w}: {k} deve ser lista nao vazia de strings")
    for k, enum in ((K_CONTEXT_CLASS, CTX_CLASS), (K_MODEL_TIER, TIERS), (K_HUMAN_GATE, GATES), (K_STATUS, STATUS)):
        if c[k] not in enum:
            e.append(f"{w}: {k} invalido '{c[k]}'")
    e += _check_adaptation(c["adaptation"], w)
    if K_DUPLICATES_OF in c and not (is_str(c[K_DUPLICATES_OF]) and ID_RE.match(c[K_DUPLICATES_OF])):
        e.append(f"{w}: duplicates_of invalido")
    if c[K_STATUS] == ST_DUP and K_DUPLICATES_OF not in c:
        e.append(f"{w}: status duplicate exige duplicates_of")
    if c[K_STATUS] == ST_DUP:
        e.append(f"{w}: duplicata deve ser fundida no sobrevivente (merged_from), nao mantida como entrada")
    return e + _check_merged_from(c, w)


def _check_merged_from(c, w):
    """merged_from: lista de {id, source{group,path,canonical}}; sem repetir o proprio id."""
    if K_MERGED_FROM not in c:
        return []
    items = c[K_MERGED_FROM]
    if not isinstance(items, list) or not items:
        return [f"{w}: merged_from deve ser lista nao vazia"]
    e = []
    for item in items:
        if not isinstance(item, dict) or set(item) != {"id", K_SOURCE} or not (is_str(item["id"]) and ID_RE.match(item["id"])):
            e.append(f"{w}: merged_from item invalido (id + source)")
        else:
            e += _check_source(item[K_SOURCE], w)
            if item["id"] == c["id"]:
                e.append(f"{w}: merged_from contem o proprio id")
    return e


def _cross_gate_rules(c, p, r, w):
    gate_none = c[K_HUMAN_GATE] == "none"
    e = []
    if p[K_EXTERNAL_SIDE_EFFECTS] == "irreversible" and (gate_none or r[K_LEVEL] not in HIGH_LEVELS):
        e.append(f"{w}: efeito irreversivel exige human_gate != none e risk high/critical")
    if r[K_LEVEL] in HIGH_LEVELS and gate_none:
        e.append(f"{w}: risk {r['level']} exige human_gate != none")
    if c[K_MODEL_TIER] == K_MECHANICAL and r[K_LEVEL] != "low":
        e.append(f"{w}: model_tier mechanical so com risk low")
    return e


def _cross_context_rules(c, sc, w):
    e = []
    if c[K_CONTEXT_CLASS] == CTX_RESTRICTED and sc[K_CONTEXTS] != [CTX_MTL]:
        e.append(f"{w}: restricted_corp exige allowed_scope.contexts == [corp_restricted]")
    if CTX_MTL in sc[K_CONTEXTS] and c[K_CONTEXT_CLASS] != CTX_RESTRICTED:
        e.append(f"{w}: contexto corp_restricted so para context_class restricted_corp")
    return e


def _cross_offensive_rules(c, r, sc, w):
    if not r.get(K_OFFENSIVE):
        return []
    e = []
    if c[K_HUMAN_GATE] == "none":
        e.append(f"{w}: ofensivo exige human_gate != none")
    if "prod" not in sc.get(K_BLOCKED_ENVIRONMENTS, []) or "prod" in sc[K_ENVIRONMENTS]:
        e.append(f"{w}: ofensivo exige prod em blocked_environments")
    if sc.get(K_REQUIRES_AUTHORIZED_SCOPE) is not True:
        e.append(f"{w}: ofensivo exige requires_authorized_scope: true")
    return e


def check_cap(c, where):
    """Checagem estrutural equivalente a capability.schema.json. Retorna lista de erros."""
    if not isinstance(c, dict):
        return [f"{where}: capacidade nao e objeto"]
    e = _check_keys(c, where)
    if e:
        return e
    w = f"{where} ({c['id']})"
    e = _check_misc(c, w) + _check_source(c[K_SOURCE], w)
    er, r = _check_risk(c["risk"], w)
    ep, p = _check_permissions(c["permissions"], w)
    es, sc = _check_scope(c["allowed_scope"], w)
    e += er + ep + es
    if e:
        return e
    return _cross_gate_rules(c, p, r, w) + _cross_context_rules(c, sc, w) + _cross_offensive_rules(c, r, sc, w)


def load_yaml(path, errors):
    try:
        with open(path, encoding="utf-8") as f:
            raw = f.read()
        return yaml.safe_load(raw), raw
    except (OSError, yaml.YAMLError) as ex:
        errors.append(f"{os.path.basename(path)}: nao foi possivel ler/parsear ({str(ex)[:120]})")
        return None, ""


def scan_text(name, raw, errors, denylist):
    for ln, line in enumerate(raw.splitlines(), 1):
        if ABS_PATH_RE.search(line):
            errors.append(f"{name}:{ln}: caminho absoluto/home detectado")
        if SECRET_RE.search(line):
            errors.append(f"{name}:{ln}: possivel segredo (padrao password/token/secret/api_key)")
        low = line.lower()
        errors.extend(f"{name}:{ln}: termo proibido da denylist" for term in denylist if term and term in low)


def _read_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def load_jsonschema(cat, manifest, errors):
    """Retorna (modulo jsonschema, schema de capacidade) ou None se indisponivel."""
    try:
        import jsonschema  # type: ignore
    except ImportError:
        return None
    try:
        cap_schema = _read_json(os.path.join(cat, "schema", "capability.schema.json"))
        cat_schema = _read_json(os.path.join(cat, "schema", "catalog.schema.json"))
    except (OSError, ValueError) as ex:
        errors.append(f"schemas JSON ilegiveis: {str(ex)[:100]}")
        return None
    errors.extend(f"catalog.yaml (schema): {er.message[:150]}" for er in jsonschema.Draft202012Validator(cat_schema).iter_errors(manifest))
    return jsonschema, cap_schema


def schema_errors(jschema, c, where):
    try:
        return [f"{where} (schema): {er.message[:150]}" for er in jschema[0].Draft202012Validator(jschema[1]).iter_errors(c)]
    except Exception as ex:  # noqa: BLE001
        return [f"{where}: falha no jsonschema ({str(ex)[:80]})"]


def _check_identity(c, where, inc, g, seen):
    """Duplicidade de id, grupo e prefixo. Atualiza `seen`."""
    cid = c["id"]
    e = []
    if cid in seen:
        e.append(f"{where}: id duplicado '{cid}' (tambem em {seen[cid]})")
    seen[cid] = inc
    if isinstance(c.get(K_SOURCE), dict) and c[K_SOURCE].get(K_GROUP) != g:
        e.append(f"{where} ({cid}): source.group difere do group do arquivo ({g})")
    if is_str(cid) and not cid.startswith(GROUPS[g] + "-"):
        e.append(f"{where} ({cid}): prefixo do id deve ser '{GROUPS[g]}-'")
    return e


def load_group_file(cat, inc, jschema, seen, errors, denylist):
    """Valida um arquivo de capacidades e retorna as capacidades lidas."""
    data, raw = load_yaml(os.path.join(cat, inc), errors)
    if data is None:
        return []
    scan_text(inc, raw, errors, denylist)
    if not isinstance(data, dict) or data.get("version") != 1 or data.get(K_GROUP) not in GROUPS or not isinstance(data.get("capabilities"), list):
        errors.append(f"{inc}: precisa de version: 1, group valido e capabilities: [...]")
        return []
    caps = []
    for i, c in enumerate(data["capabilities"]):
        where = f"{inc}[{i}]"
        errors.extend(check_cap(c, where))
        if jschema and isinstance(c, dict):
            errors.extend(schema_errors(jschema, c, where))
        if isinstance(c, dict) and "id" in c:
            errors.extend(_check_identity(c, where, inc, data[K_GROUP], seen))
            caps.append(c)
    return caps


def check_duplicates(caps, errors):
    byid = {c["id"]: c for c in caps}
    for c in caps:
        errors.extend(
            f"{c['id']}: id fundido '{m['id']}' voltou ao catalogo"
            for m in c.get(K_MERGED_FROM) or []
            if isinstance(m, dict) and m.get("id") in byid
        )
    for c in caps:
        d = c.get(K_DUPLICATES_OF)
        if not d:
            continue
        if d == c["id"] or d not in byid:
            errors.append(f"{c['id']}: duplicates_of '{d}' inexistente ou proprio")
        elif byid[d].get(K_STATUS) in INACTIVE:
            errors.append(f"{c['id']}: duplicates_of aponta para '{d}' que e {byid[d]['status']}")
        if c.get(K_STATUS) != ST_DUP:
            errors.append(f"{c['id']}: duplicates_of presente mas status != duplicate")
    return byid


def check_manifest(manifest, errors):
    """Valida campos do catalog.yaml; retorna True se pode prosseguir."""
    need = ["version", "schema_version", "generated_by", K_INCLUDES, SQUADS_KEY, POLICIES_KEY]
    miss = [k for k in need if k not in manifest]
    if miss:
        errors.append(f"catalog.yaml: campos ausentes {miss}")
        return False
    inc = manifest[K_INCLUDES]
    if not str_list(inc, 1) or len(set(inc)) != len(inc):
        errors.append("catalog.yaml: includes deve ser lista nao vazia, sem repeticao")
        return False
    return True


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--catalog", default=DEFAULT_CATALOG)
    ap.add_argument("--strict", action="store_true", help="exige squads.yaml e policies.yaml")
    args = ap.parse_args()
    cat = args.catalog
    errors, warns = [], []
    denylist = [t.strip().lower() for t in os.environ.get("AURORA_CATALOG_DENYLIST", "").split(",") if t.strip()]

    manifest, raw = load_yaml(os.path.join(cat, "catalog.yaml"), errors)
    if manifest is None:
        return finish(errors, warns, [])
    scan_text("catalog.yaml", raw, errors, denylist)
    if not check_manifest(manifest, errors):
        return finish(errors, warns, [])

    jschema = load_jsonschema(cat, manifest, errors)
    caps, seen = [], {}
    for inc in manifest[K_INCLUDES]:
        caps.extend(load_group_file(cat, inc, jschema, seen, errors, denylist))
    byid = check_duplicates(caps, errors)

    validate_squads(cat, manifest, byid, errors, warns, args.strict, denylist)
    validate_policies(cat, manifest, errors, warns, args.strict, denylist)
    return finish(errors, warns, caps)


def member_ids(m):
    if isinstance(m, str):
        return m
    if isinstance(m, dict):
        return m.get("capability") or m.get("id")
    return None


def _sq(sid, text):
    return f"squad {sid}: {text}"


def _squad_list(data, errors):
    squads = data.get("squads") if isinstance(data, dict) else None
    if isinstance(squads, dict):
        squads = [dict(v, id=k) if isinstance(v, dict) else {"id": k} for k, v in squads.items()]
    if not isinstance(squads, list):
        errors.append("squads.yaml: chave 'squads' (lista) ausente")
        return None
    return squads


def _check_member(sid, mid, byid, ctxs, errors, warns, label=""):
    cap_ = byid.get(mid)
    if cap_ is None:
        errors.append(_sq(sid, f"{label}membro inexistente '{mid}'"))
        return
    if not label and cap_[K_CONTEXT_CLASS] == CTX_RESTRICTED and CTX_MTL not in ctxs:
        errors.append(_sq(sid, f"'{mid}' restricted_corp fora de squad corp_restricted"))
    if cap_[K_STATUS] in INACTIVE:
        warns.append(_sq(sid, f"{label or 'membro '}'{mid}' esta {cap_['status']}"))


def _check_extensions(sid, ext, byid, errors, warns):
    if not isinstance(ext, dict) or ext.get("activation") != "corp_project_only":
        errors.append(_sq(sid, "restricted_extensions exige activation: corp_project_only"))
        return
    for m in ext.get("members") or []:
        _check_member(sid, member_ids(m), byid, [], errors, warns, label="restricted_extensions ")


def _check_squad(s, byid, errors, warns):
    if not isinstance(s, dict):
        errors.append("squads.yaml: item de squad invalido")
        return
    sid = s.get("id", "?")
    members = s.get("members")
    if not isinstance(members, list) or not members:
        errors.append(_sq(sid, "precisa de >=1 membro"))
        members = []
    errors.extend(_sq(sid, f"{k} ausente") for k in ("input_policy", "output_policy") if not s.get(k))
    ctxs = s.get(K_CONTEXTS) or ["generic", "project"]
    for m in members:
        _check_member(sid, member_ids(m), byid, ctxs, errors, warns)
    if s.get("restricted_extensions") is not None:
        _check_extensions(sid, s["restricted_extensions"], byid, errors, warns)


def _load_optional(cat, manifest, key, errors, warns, strict, denylist):
    """Carrega squads/policies; retorna dados ou None (pendente/ilegivel)."""
    path = os.path.join(cat, manifest[key])
    if not os.path.exists(path):
        (errors if strict else warns).append(f"{manifest[key]}: pendente")
        return None
    data, raw = load_yaml(path, errors)
    if data is not None:
        scan_text(manifest[key], raw, errors, denylist)
    return data


def validate_squads(cat, manifest, byid, errors, warns, strict, denylist):
    data = _load_optional(cat, manifest, SQUADS_KEY, errors, warns, strict, denylist)
    if data is None:
        return
    squads = _squad_list(data, errors)
    if squads is None:
        return
    ids = {s.get("id") for s in squads if isinstance(s, dict)}
    errors.extend(f"squads.yaml: squad obrigatorio ausente '{r}'" for r in REQ_SQUADS if r not in ids)
    for s in squads:
        _check_squad(s, byid, errors, warns)


def validate_policies(cat, manifest, errors, warns, strict, denylist):
    data = _load_optional(cat, manifest, POLICIES_KEY, errors, warns, strict, denylist)
    if data is None:
        return
    if not isinstance(data, dict) or not data.get("context_policy"):
        errors.append("policies.yaml: context_policy ausente")
    mp = data.get("model_policy") if isinstance(data, dict) else None
    if not isinstance(mp, dict):
        errors.append("policies.yaml: model_policy ausente")
        return
    tiers = mp.get("tiers", mp)
    for t, model in MODELS.items():
        v = tiers.get(t) if isinstance(tiers, dict) else None
        if isinstance(v, dict):
            v = v.get("model")
        if v != model:
            errors.append(f"policies.yaml: model_policy.{t} deve ser {model} (atual: {v})")


def _summary_lines(caps):
    by = Counter(c[K_SOURCE][K_GROUP] for c in caps if isinstance(c.get(K_SOURCE), dict))
    lines = [f"capacidades: {len(caps)} | grupos: " + ", ".join(f"{k}={v}" for k, v in sorted(by.items()))]
    for lbl, key in ((K_STATUS, lambda c: c.get(K_STATUS)), ("risco", lambda c: c.get("risk", {}).get(K_LEVEL)),
                     ("contexto", lambda c: c.get(K_CONTEXT_CLASS))):
        counts = sorted(Counter(key(c) for c in caps).items(), key=lambda kv: str(kv[0]))
        lines.append(f"{lbl}: " + ", ".join(f"{k}={v}" for k, v in counts))
    return lines


def report_lines(errors, warns, caps):
    lines = _summary_lines(caps) if caps else []
    lines += [f"AVISO: {w}" for w in warns]
    lines += [f"ERRO: {er}" for er in errors[:40]]
    if len(errors) > 40:
        lines.append(f"... +{len(errors) - 40} erros")
    lines.append("RESULTADO: " + (f"FALHOU ({len(errors)} erros)" if errors else "OK"))
    return lines


def finish(errors, warns, caps):
    sys.stdout.write("\n".join(report_lines(errors, warns, caps)) + "\n")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
