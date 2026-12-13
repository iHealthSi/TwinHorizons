"""Base bodies play the clips of the girl's best-matching outfit.

A base body (l2d00, one per girl 1-16) is shown on no screen of the game. Its only clip jerks the hand between
poses and it has no reaction clips. This patch copies the clips of the girl's outfit whose rig matches best
(donor rule and measurements: base_models.py) into the patch folder:

  * a curve for a parameter or part the base body lacks is dropped;
  * a parameter or part the borrowed clips leave alone keeps the value of the base body's own stand clip at time 0;
  * the base body's own clip of the same name stays playable as <name>_own.

info: "baseBody": true and "borrowed": {from, clips, ...}; catalog.behaviour then takes the donor's table rows.
"""
import json
import os
import shutil

import base_models

ID = "base-body-clips"
TITLE = "Base body plays its outfit's clips"
DESCRIPTION = ("The base body's own clip only jerks the hand between poses. This plays the clips of the girl's "
               "outfit with the closest rig instead; her own clip stays as <clip>_own.")
ORDER = 10
DEFAULT = True
VERSION = 1


def applies(key):
    return base_models.is_base(key.split("/")[1])


def apply(ctx):
    import unity_l2d   # needs UnityPy; imported here so that patch discovery works without it
    rep, start = ctx.rep, ctx.start
    params, parts = set(start["Parameters"]), set(start["Parts"])
    donor, rows = base_models.candidates(ctx)
    if not donor:
        return {"applied": False, "reason": "no other model of %s has %d screen clips" % (ctx.girl, base_models.MIN_CLIPS)}
    # the base look: the base body's own stand clip at time 0, where it differs from the prefab start value
    rest = {}
    for name, mo in rep["motions"].items():
        if name.lower().endswith("_stand"):
            with open(ctx.original(mo["file"]), encoding="utf-8") as f:
                for (target, cid), v in base_models.first_values(json.load(f)).items():
                    sv = (start["Parameters"] if target == "Parameter" else start["Parts"]).get(cid)
                    if sv is not None and abs(v - sv) > 1e-4:
                        rest[(target, cid)] = v
    b = unity_l2d.Bundle(os.path.join(ctx.girl_dir, donor + ".u"))
    clips = b.clips(b.paths())
    motions = {}
    kept_total = dropped_total = rest_total = 0
    renamed = []
    src = ctx.girl + "/" + donor
    for name, (_, m) in sorted(clips.items()):
        m.pop("_unknownBindings", None)
        curves = [c for c in m["Curves"] if (c["Target"] == "Parameter" and c["Id"] in params)
                  or (c["Target"] == "PartOpacity" and c["Id"] in parts)]
        dropped_total += len(m["Curves"]) - len(curves)
        if not curves:
            continue
        kept_total += len(curves)
        driven = {(c["Target"], c["Id"]) for c in curves}
        dur = m["Meta"]["Duration"]
        for (target, cid), v in sorted(rest.items()):
            if (target, cid) not in driven:
                curves.append({"Target": target, "Id": cid, "Segments": [0.0, v, 0, dur, v]})
                rest_total += 1
        m["Curves"] = unity_l2d.sort_curves(curves)   # the framework stops at the first curve out of order
        m["Meta"]["CurveCount"] = len(curves)
        m["Meta"]["TotalSegmentCount"] = sum(unity_l2d.Bundle.count_segments(c["Segments"]) for c in curves)
        m["Meta"]["TotalPointCount"] = sum(unity_l2d.Bundle.count_points(c["Segments"]) for c in curves)
        if name in rep["motions"]:
            # the base body's own clip of this name: a copy named <name>_own (the page names a clip after its file)
            own = dict(rep["motions"][name])
            own_name = name + base_models.OWN_SUFFIX
            shutil.copyfile(ctx.original(own["file"]), ctx.clip_path(own_name))
            own["file"] = ctx.clip_rel(own_name)
            motions[own_name] = own
            renamed.append(name)
        with open(ctx.clip_path(name), "w", encoding="utf-8") as f:
            json.dump(m, f, ensure_ascii=False, separators=(",", ":"))
        motions[name] = {"file": ctx.clip_rel(name), "duration": dur, "loop": m["Meta"]["Loop"],
                         "curves": len(curves), "borrowedFrom": src}
    rig = {k: v for k, v in next(r for r in rows if r["model"] == donor).items() if k != "skin"}
    borrowed = {"from": src, "clips": sum(1 for v in motions.values() if v.get("borrowedFrom")),
                "curvesKept": kept_total, "curvesDropped": dropped_total, "restCurvesAdded": rest_total,
                "restValues": {"%s:%s" % k: v for k, v in sorted(rest.items())}, "ownClipsRenamed": renamed,
                "donorRig": rig,
                "rule": "base parameters covered within %g of the best, then fewest extra parameters and parts, "
                        ">= %d clips" % (base_models.COVER_TIE, base_models.MIN_CLIPS)}
    return {"applied": True, "motions": motions, "info": {"baseBody": True, "borrowed": borrowed},
            "details": {"candidates": [{k: v for k, v in r.items() if k != "skin"} for r in rows]}}
