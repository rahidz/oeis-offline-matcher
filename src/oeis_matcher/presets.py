from __future__ import annotations

import math


PRESETS = {
    "fast": {
        "max_depth": 1,
        "limit": 5,
        "tlimit": 5,
        "scale_values": "-2,-1,2",
        "shift_values": "1",
        "beta_values": "",
        "decimate": "",
        "extra_transforms": "",
        "similar": 0,
        "combos": 0,
        "transform_min_score": 0.0,
        "transform_max_complexity": None,
        "combo_candidates": 20,
        "combo_coeffs": "-2,-1,1,2",
        "combo_max_shift": 0,
        "combo_max_checks": 100000,
        "combo_max_time": 2.0,
        "transform_max_time": 2.0,
        "exact_max_time": 2.0,
        "similarity_max_time": 1.0,
        "candidate_max_time": 1.0,
        "combo_candidate_max_time": 1.0,
        "total_max_time": 10.0,
        # combo subcommand aliases
        "coeffs": "-2,-1,1,2",
        "candidates": 20,
        "max_shift": 0,
        "max_shift_back": 0,
        "max_checks": 100000,
        "max_time": 2.0,
        "triples": 0,
        "triple_candidates": 15,
        "triple_max_checks": 120000,
        "triple_max_time": 2.0,
        "combo_unfiltered": False,
        "combo_expanded": False,
        "combo_expanded_max_time": 3.0,
        "modclass": 0,
        "modclass_moduli": "2,3",
        "modclass_max_time": 3.0,
        "expanded": False,
        "stream": False,
    },
    "deep": {
        "max_depth": 2,
        "limit": 15,
        "tlimit": 60,
        "scale_values": "-4,-3,-2,-1,2,3,4",
        "shift_values": "1,2,3",
        "beta_values": "-1,1",
        "decimate": "2,3:1",
        "extra_transforms": "diff2,cumprod,reverse,evenodd,movsum2,binomial,movsum3",
        "similar": 10,
        "combos": 10,
        "transform_min_score": 0.6,
        "transform_max_complexity": 5.5,
        "combo_candidates": 60,
        "combo_coeffs": "-3,-2,-1,1,2,3",
        "combo_max_shift": 2,
        "combo_max_checks": 400000,
        "combo_max_time": 30.0,
        "transform_max_time": 30.0,
        "exact_max_time": 10.0,
        "similarity_max_time": 10.0,
        "candidate_max_time": 15.0,
        "combo_candidate_max_time": 15.0,
        "total_max_time": 120.0,
        # combo subcommand aliases
        "coeffs": "-3,-2,-1,1,2,3",
        "candidates": 60,
        "max_shift": 2,
        "max_shift_back": 0,
        "max_checks": 400000,
        "max_time": 30.0,
        "triples": 4,
        "triple_candidates": 30,
        "triple_max_checks": 350000,
        "triple_max_time": 30.0,
        "combo_unfiltered": False,
        "combo_expanded": False,
        "combo_expanded_max_time": 3.0,
        "modclass": 0,
        "modclass_moduli": "2,3",
        "modclass_max_time": 3.0,
        "expanded": False,
        "stream": False,
    },
    "max": {
        # “Find all the things”: wide transform search + combos/triples, generous caps and long timeouts.
        "max_depth": 2,
        "limit": 25,
        "tlimit": 80,
        "scale_values": "-5,-4,-3,-2,-1,2,3,4,5",
        "shift_values": "-1,1,2,3,4",
        "beta_values": "-3,-2,-1,1,2,3",
        "decimate": "2,3:1,4:1",
        "extra_transforms": (
            "diff2,cumprod,altsign,reverse,evenodd,movsum2,movsum3,movsum4,"
            "binomial,invbinomial,euler,eulerogf,inveulerogf,stirling1,stirling2,"
            "invstirling1,invstirling2,ogfinv,seriesrev,hankel,sfraction,jfraction,mobius,digitsum10,popcount,"
            "mod2,xorindex,rle,rledec,concat,log2,loge,exp2,omega,bigomega,tau,sigma,"
            "phi,v2,vp3,vp5,lpf,gpf,rad,squarefree,liouville,ratioint,indexsquare,"
            "primeindex,indexpow2,indexfactorial,indextri,indexfib,indexpowk3,indexpowk4"
        ),
        "similar": 20,
        "combos": 20,
        "transform_min_score": 0.8,
        "transform_max_complexity": 7.0,
        "combo_candidates": 250,
        "combo_coeffs": "-5,-4,-3,-2,-1,1,2,3,4,5",
        "combo_max_shift": 5,
        # Allow a small amount of backward shift for combo discovery (enables
        # identities like Lucas from shifted Fibonacci without exploding search).
        "combo_max_shift_back": 1,
        "combo_max_checks": 2_000_000,
        "combo_max_time": 1800.0,
        "transform_max_time": 1800.0,
        "exact_max_time": 120.0,
        "similarity_max_time": 180.0,
        "candidate_max_time": 300.0,
        "combo_candidate_max_time": 300.0,
        "total_max_time": 3600.0,
        # combo subcommand aliases
        "coeffs": "-5,-4,-3,-2,-1,1,2,3,4,5",
        "candidates": 250,
        "max_shift": 5,
        "max_shift_back": 1,
        "max_checks": 2_000_000,
        "max_time": 1800.0,
        "triples": 10,
        "triple_candidates": 200,
        "triple_max_checks": 2_000_000,
        "triple_max_time": 1800.0,
        # Enable per-component transforms in combo/pointwise/convolution searches.
        # This is still bounded by time/check caps and tends to surface useful
        # “explain the sequence” decompositions.
        "component_transforms": "id,diff,partial_sum",
        "combo_component_transforms": "id,diff,partial_sum",
        # For combinations, also try an expanded (DB-wide prefix index) triple search.
        # This is slower than the normal candidate-pool approach but catches cases where
        # components don't resemble the query.
        "combo_unfiltered": True,
        "combo_expanded": True,
        "combo_expanded_max_time": 1800.0,
        "combo_expanded_anchors": 800,
        # Mod-class (interleave) decompositions a(mn+r)=X_r(n+s_r).
        "modclass": 10,
        "modclass_moduli": "2,3",
        "modclass_max_time": 3.0,
        # Optional symbolic/numeric candidate discovery (combo/analyze).
        "discovery": True,
        "discovery_limit": 16,
        "discovery_max_time": 3.0,
        "discovery_tools": "sympy",
        "combo_discovery": True,
        "combo_discovery_limit": 16,
        "combo_discovery_max_time": 3.0,
        "combo_discovery_tools": "sympy",
        "wide_prefilter": True,
        "combo_wide_prefilter": True,
        # combo subcommand expanded triple/pair fallback
        "expanded": True,
        "expanded_max_time": 1800.0,
        "expanded_anchors": 800,
        "stream": True,
        # Pointwise + convolution combo search (analyze pipeline)
        "pointwise_ops": "mul,gcd,lcm",
        "pointwise_limit": 10,
        "convolution_ops": "cauchy,dirichlet",
        "convolution_limit": 5,
    },
}


def _parse_int_list(text: str) -> list[int]:
    parts = [p.strip() for p in text.split(",")]
    out = []
    for p in parts:
        if p == "":
            continue
        try:
            out.append(int(p))
        except ValueError:
            continue
    return out


def _parse_decimate(text: str) -> list[tuple[int, int]]:
    if not text:
        return []
    out: list[tuple[int, int]] = []
    parts = [p.strip() for p in text.split(",") if p.strip()]
    for p in parts:
        if ":" in p:
            c_str, d_str = p.split(":", 1)
            try:
                c = int(c_str)
                d = int(d_str)
                out.append((c, d))
            except ValueError:
                continue
        else:
            try:
                c = int(p)
                out.append((c, 0))
            except ValueError:
                continue
    return out


def _parse_extra_transforms(text: str) -> dict:
    names = {s.strip().lower() for s in text.split(",") if s.strip()}
    movsum_windows: list[int] = []
    mod_values: list[int] = []
    digit_bases: list[int] = []
    vp_values: list[int] = []
    index_power_values: list[int] = []
    for n in names:
        if n.startswith("movsum") and n[6:].isdigit():
            movsum_windows.append(int(n[6:]))
        if n.startswith("mod") and n[3:].lstrip("+-").isdigit():
            try:
                mod_values.append(int(n[3:]))
            except ValueError:
                pass
        if n.startswith("digitsum") and n[8:].isdigit():
            try:
                digit_bases.append(int(n[8:]))
            except ValueError:
                pass
        if n.startswith("vp") and n[2:].isdigit():
            try:
                p = int(n[2:])
                if p > 1:
                    vp_values.append(p)
            except ValueError:
                pass
        if n.startswith("indexpowk") and n[9:].isdigit():
            try:
                k = int(n[9:])
                if k >= 2:
                    index_power_values.append(k)
            except ValueError:
                pass
    return {
        "diff2": "diff2" in names,
        "hankel": "hankel" in names,
        "sfraction": "sfraction" in names,
        "jfraction": "jfraction" in names,
        "cumprod": "cumprod" in names,
        "popcount": "popcount" in names,
        "digitsum": "digitsum" in names or any(n.startswith("digitsum") for n in names),
        "alt_sign": "altsign" in names or "alt_sign" in names,
        "reverse": "reverse" in names,
        "evenodd": "evenodd" in names,
        "binomial": "binomial" in names,
        "inv_binomial": "invbinomial" in names or "inv_binomial" in names,
        "euler": "euler" in names,
        "euler_ogf": "eulerogf" in names or "euler_ogf" in names,
        "inv_euler_ogf": "inveulerogf" in names or "inv_euler_ogf" in names,
        "stirling1": "stirling1" in names,
        "stirling2": "stirling2" in names,
        "inv_stirling1": "invstirling1" in names or "inv_stirling1" in names,
        "inv_stirling2": "invstirling2" in names or "inv_stirling2" in names,
        "ogf_inverse": "ogfinv" in names or "ogf_inverse" in names or "ogf_inv" in names,
        "series_reversion": "seriesrev" in names or "seriesreversion" in names or "series_reversion" in names,
        "mobius": "mobius" in names,
        "rle_dec": "rledec" in names or "rle_dec" in names,
        "movsum_windows": tuple(sorted(set(movsum_windows))),
        "mod_values": tuple(sorted(set(mod_values))),
        "digit_bases": tuple(sorted(set(digit_bases))),
        "vp_values": tuple(sorted(set(vp_values))),
        "xor_index": "xorindex" in names,
        "rle": "rle" in names,
        "concat": "concat" in names,
        "log_bases": tuple(
            sorted(
                {
                    2.0 if n == "log2" else 10.0 if n == "log10" else math.e
                    for n in names
                    if n in ("log2", "log10", "loge")
                }
            )
        ),
        "exp_bases": tuple(
            sorted(
                {
                    float(n[3:])
                    for n in names
                    if n.startswith("exp") and n[3:].lstrip("+-").isdigit()
                }
            )
        ),
        "omega": "omega" in names,
        "bigomega": "bigomega" in names,
        "tau": "tau" in names,
        "sigma": "sigma" in names,
        "phi": "phi" in names,
        "v2": "v2" in names,
        "lpf": "lpf" in names,
        "gpf": "gpf" in names,
        "rad": "rad" in names,
        "squarefree": "squarefree" in names,
        "liouville": "liouville" in names,
        "ratio_int": "ratioint" in names or "ratio_int" in names,
        "index_square": "indexsquare" in names,
        "prime_index": "primeindex" in names,
        "index_pow2": "indexpow2" in names,
        "index_factorial": "indexfactorial" in names,
        "index_triangular": "indextriangular" in names or "indextri" in names,
        "index_fibonacci": "indexfibonacci" in names or "indexfib" in names,
        "index_power_values": tuple(sorted(set(index_power_values))),
    }


def transform_parameters(*, scale_values, beta_values, shift_values, decimate, extra_transforms,
                         no_diff=False, no_partial_sum=False, no_abs=False, no_gcd_norm=False) -> dict:
    extras = _parse_extra_transforms(extra_transforms)
    return dict(
        scale_values=_parse_int_list(scale_values),
        beta_values=_parse_int_list(beta_values),
        shift_values=_parse_int_list(shift_values),
        allow_alt_sign=extras["alt_sign"],
        allow_diff=not no_diff,
        diff_orders=(1, 2) if (not no_diff and extras["diff2"]) else (1,),
        allow_partial_sum=not no_partial_sum,
        allow_cumprod=extras["cumprod"],
        allow_abs=not no_abs,
        allow_gcd_norm=not no_gcd_norm,
        decimate_params=_parse_decimate(decimate),
        allow_reverse=extras["reverse"],
        allow_even_odd=extras["evenodd"],
        moving_sum_windows=extras["movsum_windows"],
        allow_popcount=extras["popcount"],
        allow_digit_sum=extras["digitsum"],
        digit_sum_bases=extras["digit_bases"],
        modulus_values=extras["mod_values"],
        allow_xor_index=extras["xor_index"],
        allow_rle=extras["rle"],
        allow_rle_decode=extras["rle_dec"],
        allow_concat=extras["concat"],
        allow_binomial=extras["binomial"],
        allow_inverse_binomial=extras["inv_binomial"],
        allow_euler=extras["euler"],
        allow_euler_ogf=extras["euler_ogf"],
        allow_inverse_euler_ogf=extras["inv_euler_ogf"],
        allow_stirling1=extras["stirling1"],
        allow_stirling2=extras["stirling2"],
        allow_inverse_stirling1=extras["inv_stirling1"],
        allow_inverse_stirling2=extras["inv_stirling2"],
        allow_ogf_inverse=extras["ogf_inverse"],
        allow_series_reversion=extras["series_reversion"],
        allow_mobius=extras["mobius"],
        allow_log=bool(extras["log_bases"]),
        log_bases=extras["log_bases"],
        allow_exp=bool(extras["exp_bases"]),
        exp_bases=extras["exp_bases"],
        allow_omega=extras["omega"],
        allow_bigomega=extras["bigomega"],
        allow_tau=extras["tau"],
        allow_sigma=extras["sigma"],
        allow_phi=extras["phi"],
        allow_v2=extras["v2"],
        vp_values=extras["vp_values"],
        allow_lpf=extras["lpf"],
        allow_gpf=extras["gpf"],
        allow_rad=extras["rad"],
        allow_squarefree=extras["squarefree"],
        allow_liouville=extras["liouville"],
        allow_ratio_int=extras["ratio_int"],
        allow_index_square=extras["index_square"],
        allow_prime_index=extras["prime_index"],
        allow_index_pow2=extras["index_pow2"],
        allow_index_factorial=extras["index_factorial"],
        allow_index_triangular=extras["index_triangular"],
        allow_index_fibonacci=extras["index_fibonacci"],
        index_power_values=extras["index_power_values"],
        allow_hankel=extras["hankel"],
        allow_s_fraction=extras["sfraction"],
        allow_j_fraction=extras["jfraction"],
    )
