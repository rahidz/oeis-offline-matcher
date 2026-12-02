import random

from oeis_matcher.transforms import (
    _factor,
    abs_transform,
    alternating_sign_transform,
    euler_ogf_transform,
    euler_transform,
    hankel_transform,
    inverse_euler_ogf_transform,
    inverse_binomial_transform,
    ogf_inverse_transform,
    inverse_stirling1_transform,
    inverse_stirling2_transform,
    diff_transform,
    diff_k_transform,
    gcd_normalize_transform,
    make_shift,
    partial_sum_transform,
    decimate_transform,
    cumulative_product_transform,
    popcount_transform,
    digit_sum_transform,
    reverse_transform,
    even_terms_transform,
    odd_terms_transform,
    moving_sum_transform,
    mod_transform,
    xor_index_transform,
    run_length_encode_transform,
    run_length_decode_transform,
    mobius_transform,
    concat_index_value_transform,
    j_fraction_transform,
    s_fraction_transform,
    log_transform,
    exp_transform,
    omega_transform,
    big_omega_transform,
    tau_transform,
    sigma_transform,
    phi_transform,
    vp_transform,
    least_prime_factor_transform,
    greatest_prime_factor_transform,
    radical_transform,
    squarefree_indicator_transform,
    liouville_transform,
    v2_transform,
    square_index_transform,
    prime_index_transform,
    triangular_index_transform,
    fibonacci_index_transform,
    power_index_transform,
    ratio_int_transform,
    series_reversion_transform,
    binomial_transform,
    stirling1_transform,
    stirling2_transform,
)


def test_diff_transform():
    diff = diff_transform().apply([1, 3, 6, 10])
    assert diff == [2, 3, 4]


def test_diff_k_transform():
    diff2 = diff_k_transform(2).apply([1, 3, 6, 10])
    assert diff2 == [1, 1]


def test_partial_sum_transform():
    ps = partial_sum_transform().apply([1, 2, 3])
    assert ps == [1, 3, 6]


def test_shift_transform():
    shift2 = make_shift(2).apply([0, 1, 2, 3, 4])
    assert shift2 == [2, 3, 4]
    shift_neg = make_shift(-2).apply([0, 1, 2, 3, 4])
    assert shift_neg == [0, 1, 2]


def test_abs_transform():
    result = abs_transform().apply([-1, 0, 5, -7])
    assert result == [1, 0, 5, 7]


def test_alternating_sign_transform():
    out = alternating_sign_transform().apply([1, 2, 3, 4, 5])
    assert out == [1, -2, 3, -4, 5]


def test_gcd_normalize_transform():
    norm = gcd_normalize_transform().apply([2, 4, 6])
    assert norm == [1, 2, 3]


def test_decimate_transform():
    dec = decimate_transform(2, 0).apply([1, 2, 3, 4, 5])
    assert dec == [1, 3, 5]
    assert decimate_transform(2, 1).apply([1, 2, 3, 4]) == [2, 4]
    assert decimate_transform(2, -1).apply([1, 2, 3, 4]) == []


def test_cumulative_product_transform():
    cp = cumulative_product_transform().apply([1, 2, 3, 4])
    assert cp == [1, 2, 6, 24]


def test_popcount_transform():
    pc = popcount_transform().apply([1, 2, 3, 7])
    assert pc == [1, 1, 2, 3]


def test_digit_sum_transform():
    ds = digit_sum_transform().apply([0, 12, -305])
    assert ds == [0, 3, 8]
    ds2 = digit_sum_transform(2).apply([3, 4])
    assert ds2 == [2, 1]
    assert digit_sum_transform(16).apply([-0xFA, 0xAB]) == [25, 21]
    assert digit_sum_transform(1).apply([2]) == []
    assert digit_sum_transform(0).apply([2]) == []


def test_reverse_transform():
    rev = reverse_transform().apply([1, 2, 3])
    assert rev == [3, 2, 1]


def test_even_odd_transforms():
    even = even_terms_transform().apply([1, 2, 3, 4, 5])
    odd = odd_terms_transform().apply([1, 2, 3, 4, 5])
    assert even == [1, 3, 5]
    assert odd == [2, 4]


def test_moving_sum_transform():
    mv = moving_sum_transform(2).apply([1, 2, 3, 4])
    assert mv == [3, 5, 7]


def test_mod_and_xor_index_transforms():
    mod = mod_transform(5).apply([7, 11, -1])
    assert mod == [2, 1, 4]
    xor = xor_index_transform().apply([1, 2, 3])
    # 1^0=1, 2^1=3, 3^2=1
    assert xor == [1, 3, 1]


def test_run_length_encode_transform():
    rle = run_length_encode_transform().apply([1, 1, 2, 2, 2, 3])
    assert rle == [2, 3, 1]


def test_mobius_transform_basic():
    # a_n = n => Möbius transform gives phi(n)
    mob = mobius_transform().apply([1, 2, 3, 4, 5, 6])
    assert mob[:6] == [1, 1, 2, 2, 4, 2]
    # constant ones -> [1,0,0,...]
    mob2 = mobius_transform().apply([1, 1, 1, 1])
    assert mob2 == [1, 0, 0, 0]


def test_concat_index_value_transform():
    concat = concat_index_value_transform().apply([3, 5, 12])
    assert concat == [13, 25, 312]
    concat2 = concat_index_value_transform(2).apply([1, 1, 1])
    # base-2: indices 1,2,3 are "1","10","11" and a_n=1 => 11, 101, 111 (base2 -> 3,5,7 decimal)
    assert concat2 == [3, 5, 7]
    assert concat_index_value_transform(16).apply([0xA, -0xFF, 0]) == [0x1A, -0x2FF, 0x30]
    assert concat_index_value_transform(100).apply([99]) == [199]
    assert concat_index_value_transform(1).apply([1]) == []
    assert concat_index_value_transform().apply([10**4400]) == [11 * 10**4400]


def test_rle_decode_transform():
    rld = run_length_decode_transform().apply([2, 9, 1, 5])
    assert rld == [9, 9, 5]
    # odd length should give empty
    assert run_length_decode_transform().apply([1, 2, 3]) == []
    # very large expansion should be rejected
    assert run_length_decode_transform().apply([20000, 1]) == []
    assert run_length_decode_transform(max_len=3).apply([2, 9, 1, 5, 0, 7]) == [9, 9, 5]
    assert run_length_decode_transform(max_len=3).apply([2, 9, 2, 5]) == []


def test_log_and_exp_transforms():
    log2 = log_transform(2.0).apply([1, 2, 4, 8])
    assert log2 == [0, 1, 2, 3]
    # exp base 2 with small exponents
    exp2 = exp_transform(2.0).apply([0, 1, 2, 3])
    assert exp2 == [1, 2, 4, 8]
    # log drops on nonpositive
    assert log_transform(2.0).apply([0, 1]) == []
    # exp drops on huge overflow
    assert exp_transform(2.0).apply([1000]) == []


def test_arithmetic_function_transforms():
    seq = [1, 2, 4, 12]
    omega = omega_transform().apply(seq)
    big = big_omega_transform().apply(seq)
    tau = tau_transform().apply(seq)
    sigma = sigma_transform().apply(seq)
    phi = phi_transform().apply(seq)
    v2 = v2_transform().apply(seq)

    assert omega == [0, 1, 1, 2]
    assert big == [0, 1, 2, 3]
    assert tau == [1, 2, 3, 6]
    assert sigma == [1, 3, 7, 28]
    assert phi == [1, 1, 2, 4]
    assert v2 == [0, 1, 2, 2]


def test_additional_arithmetic_transforms():
    seq = [1, 2, 4, 6, 12]
    vp3 = vp_transform(3).apply(seq)
    lpf = least_prime_factor_transform().apply(seq)
    gpf = greatest_prime_factor_transform().apply(seq)
    rad = radical_transform().apply(seq)
    sqf = squarefree_indicator_transform().apply(seq)
    liou = liouville_transform().apply(seq)

    assert vp3 == [0, 0, 0, 1, 1]
    assert lpf == [1, 2, 2, 2, 2]
    assert gpf == [1, 2, 2, 3, 3]
    assert rad == [1, 2, 2, 6, 6]
    assert sqf == [1, 1, 0, 1, 0]
    assert liou == [1, -1, 1, 1, -1]


def test_factorization_above_old_trial_cutoff_and_64_bits():
    prime = 2**89 - 1
    semiprime = 999_983 * prime
    assert _factor(semiprime) == {999_983: 1, prime: 1}
    assert _factor(prime**2) == {prime: 2}
    assert tau_transform().apply([semiprime, -prime**2]) == [4, 3]
    assert phi_transform().apply([semiprime]) == [999_982 * (prime - 1)]


def test_factorization_never_outputs_a_probable_prime_as_proven():
    # Smallest simultaneous strong pseudoprime for bases 2..37.
    n = 318_665_857_834_031_151_167_461
    factors = _factor(n)
    assert factors is None or factors == {399_165_290_221: 1, 798_330_580_441: 1}
    assert omega_transform().apply([(2**61 - 1) * (2**89 - 1)]) == []


def test_index_based_transforms():
    seq = [10, 11, 12, 13, 14, 15]
    sq = square_index_transform().apply(seq)
    primes = prime_index_transform().apply(seq)

    # indices 0^2=0,1^2=1,2^2=4 -> 10,11,14
    assert sq == [10, 11, 14]
    # primes 2,3,5 -> indices 1,2,4 -> 11,12,14
    assert primes == [11, 12, 14]


def test_additional_index_and_ratio_transforms():
    seq = [10, 11, 12, 13, 14, 15, 16, 17, 18]
    tri = triangular_index_transform().apply(seq)
    fib = fibonacci_index_transform().apply(seq)
    pow3 = power_index_transform(3).apply(seq)
    ratio = ratio_int_transform().apply([1, 2, 4, 8, 16])
    ratio_fail = ratio_int_transform().apply([2, 3, 6])

    # triangular indices 0,1,3,6 -> 10,11,13,16
    assert tri == [10, 11, 13, 16]
    # monotone Fibonacci-style indices 0,1,2,3,5,8 -> 10,11,12,13,15,18
    assert fib == [10, 11, 12, 13, 15, 18]
    # cube indices 0,1,8
    assert pow3 == [10, 11, 18]
    assert ratio == [2, 2, 2, 2]
    assert ratio_fail == []


def test_inverse_binomial_roundtrip():
    base = [1, 2, 3, 4, 5]
    b = binomial_transform().apply(base)
    inv = inverse_binomial_transform().apply(b)
    assert inv == base


def test_euler_ogf_transform_and_inverse_roundtrip():
    base = [0, 1, 1, 1, 1, 1]
    e = euler_ogf_transform().apply(base)
    assert e == [1, 1, 2, 3, 5, 7]
    inv = inverse_euler_ogf_transform().apply(e)
    assert inv == base
    assert inverse_euler_ogf_transform().apply([0, 1, 2, 3]) == []


def test_divisor_transform_index_conventions():
    seq = [19, 2, -1, 4, 5]
    assert euler_transform().apply(seq) == [19, 2, 0, 14, 20]
    assert euler_ogf_transform().apply(seq) == euler_ogf_transform().apply([0, *seq[1:]])
    assert mobius_transform().apply(seq) == [19, -17, -20, 2, -14]


def test_hankel_determinants_with_singular_prefixes():
    hankel = hankel_transform()
    assert hankel.apply([1, 1, 2, 5, 14, 42, 132]) == [1, 1, 1, 1]
    assert hankel.apply([0, 1, 0]) == [0, -1]
    assert hankel.apply([1, 1, 1, 6, 36]) == [1, 0, -25]
    assert hankel_transform(max_terms=2).apply([1, 1, 2, 5, 14]) == [1, 1]
    assert hankel.apply([1, 2, 2**2048]) == [1]


def test_s_and_j_fraction_coefficients():
    catalan = [1, 1, 2, 5, 14, 42, 132]
    assert s_fraction_transform().apply(catalan) == [1] * 6
    assert j_fraction_transform().apply(catalan) == [1, 2, 2]
    assert j_fraction_transform("beta").apply(catalan) == [1] * 3

    binomial = [2, 4, 12, 40, 140, 504, 1848]
    assert s_fraction_transform().apply(binomial) == [2, 1, 1, 1, 1, 1]
    assert j_fraction_transform().apply(binomial) == [2, 2, 2]
    assert j_fraction_transform("beta").apply(binomial) == [2, 1, 1]
    assert s_fraction_transform().apply([1, 2, 4, 8]) == [2, 0]
    assert s_fraction_transform().apply([1, 2, 2]) == [2, -1]  # Negative c2 is valid.
    assert s_fraction_transform().apply([1, 0, 1]) == []  # Zero c1 cannot explain x^2.
    assert j_fraction_transform("beta").apply([1, 2]) == []  # Need x^2 to infer beta.


def test_stirling_transform_roundtrips():
    base = [0, 1, 2, 3, 4, 5]

    s1 = stirling1_transform().apply(base)
    assert inverse_stirling1_transform().apply(s1) == base

    s2 = stirling2_transform().apply(base)
    assert inverse_stirling2_transform().apply(s2) == base


def test_ogf_inverse_transform():
    seq = [1, -2, 1, 0, 0, 0]
    inv = ogf_inverse_transform().apply(seq)
    assert inv == [1, 2, 3, 4, 5, 6]
    assert ogf_inverse_transform().apply([0, 1, 2]) == []
    assert ogf_inverse_transform().apply([2, 1, 0]) == []


def test_series_reversion_transform():
    # F(x)=x-x^2 -> G(x)=x+x^2+2x^3+5x^4+14x^5+...
    seq = [0, 1, -1, 0, 0, 0]
    rev = series_reversion_transform().apply(seq)
    assert rev == [0, 1, 1, 2, 5, 14]
    assert series_reversion_transform().apply([1, 1, 0]) == []
    assert series_reversion_transform().apply([0, 2, 1, 0]) == []


def test_seeded_integer_transform_roundtrips():
    """Broad, replayable algebraic checks beyond the named examples above."""
    rng = random.Random(20260713)
    for _ in range(24):
        seq = [rng.randint(-8, 8) for _ in range(rng.randint(3, 10))]
        assert inverse_binomial_transform().apply(binomial_transform().apply(seq)) == seq
        assert binomial_transform().apply(inverse_binomial_transform().apply(seq)) == seq
        assert inverse_stirling1_transform().apply(stirling1_transform().apply(seq)) == seq
        assert inverse_stirling2_transform().apply(stirling2_transform().apply(seq)) == seq
        assert alternating_sign_transform().apply(alternating_sign_transform().apply(seq)) == seq
        assert reverse_transform().apply(reverse_transform().apply(seq)) == seq


def test_seeded_generating_function_roundtrips():
    rng = random.Random(20260714)
    for _ in range(16):
        seq = [rng.choice((-1, 1)), *[rng.randint(-3, 3) for _ in range(7)]]
        inverse = ogf_inverse_transform(max_abs=10**30).apply(seq)
        assert inverse
        assert ogf_inverse_transform(max_abs=10**30).apply(inverse) == seq

        euler_input = [0, *[rng.randint(-2, 3) for _ in range(7)]]
        euler = euler_ogf_transform().apply(euler_input)
        assert euler
        assert inverse_euler_ogf_transform().apply(euler) == euler_input

        reverted_input = [0, rng.choice((-1, 1)), *[rng.randint(-2, 2) for _ in range(6)]]
        reverted = series_reversion_transform(max_abs=10**30).apply(reverted_input)
        assert reverted
        assert series_reversion_transform(max_abs=10**30).apply(reverted) == reverted_input
