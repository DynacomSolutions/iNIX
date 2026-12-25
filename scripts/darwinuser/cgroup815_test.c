/* 15.815: deterministic host unit test for cgroup v2 CPU/memory limit parsing and DXRUN_NCPU override. */
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include "dxrun/cgroup.h"

int main(void) {
    /* cpu.max parsing */
    assert(dx_parse_cpu_max("400000 100000\n", 14) == 4);
    assert(dx_parse_cpu_max("150000 100000\n", 14) == 2);
    assert(dx_parse_cpu_max("50000 100000\n", 13) == 1);
    assert(dx_parse_cpu_max("max 100000\n", 11) == 0);
    assert(dx_parse_cpu_max("max\n", 4) == 0);
    assert(dx_parse_cpu_max("0 100000\n", 9) == 0);
    assert(dx_parse_cpu_max("400000 0\n", 9) == 0);
    assert(dx_parse_cpu_max("99999999 100000\n", 16) == 64);
    assert(dx_parse_cpu_max("18446744073709551615 100000", 27) == 64);
    assert(dx_parse_cpu_max("", 0) == 0);
    assert(dx_parse_cpu_max("garbage", 7) == 0);

    /* memory.max parsing */
    assert(dx_parse_mem_max("12884901888\n", 12) == 12884901888ull);
    assert(dx_parse_mem_max("128\n", 4) == 128ull);
    assert(dx_parse_mem_max("128", 3) == 128ull);
    assert(dx_parse_mem_max("128abc", 6) == 0);
    assert(dx_parse_mem_max("128 abc\n", 8) == 0);
    assert(dx_parse_mem_max("max\n", 4) == 0);
    assert(dx_parse_mem_max("0\n", 2) == 0);
    assert(dx_parse_mem_max("", 0) == 0);
    assert(dx_parse_mem_max("abc", 3) == 0);

    /* DXRUN_NCPU env parsing */
    assert(dx_parse_ncpu_env(NULL) == 0);
    assert(dx_parse_ncpu_env("") == 0);
    assert(dx_parse_ncpu_env("0") == 0);
    assert(dx_parse_ncpu_env("-2") == 0);
    assert(dx_parse_ncpu_env("4x") == 0);
    assert(dx_parse_ncpu_env("1") == 1);
    assert(dx_parse_ncpu_env("4") == 4);
    assert(dx_parse_ncpu_env("128") == 64);

    /* DXRUN_NICE env parsing */
    assert(dx_parse_nice_env(NULL) == 0);
    assert(dx_parse_nice_env("") == 0);
    assert(dx_parse_nice_env("0") == 0);
    assert(dx_parse_nice_env("-5") == 0);
    assert(dx_parse_nice_env("10x") == 0);
    assert(dx_parse_nice_env("1") == 1);
    assert(dx_parse_nice_env("10") == 10);
    assert(dx_parse_nice_env("15") == 15);
    assert(dx_parse_nice_env("19") == 19);
    assert(dx_parse_nice_env("25") == 19);

    /* Effective ncpu */
    assert(dx_effective_ncpu(64, 4, 0) == 4);
    assert(dx_effective_ncpu(2, 4, 0) == 2);
    assert(dx_effective_ncpu(64, 0, 0) == 64);
    assert(dx_effective_ncpu(128, 0, 0) == 64);
    assert(dx_effective_ncpu(0, 0, 0) == 1);
    assert(dx_effective_ncpu(64, 4, 2) == 2);
    assert(dx_effective_ncpu(2, 4, 8) == 8);
    assert(dx_effective_ncpu(2, 4, 99) == 64);

    /* Effective memsize */
    assert(dx_effective_memsize(256ull << 30, 12ull << 30) == (12ull << 30));
    assert(dx_effective_memsize(8ull << 30, 12ull << 30) == (8ull << 30));
    assert(dx_effective_memsize(256ull << 30, 0) == (256ull << 30));
    assert(dx_effective_memsize(0, 0) == (8ull << 30));
    assert(dx_effective_memsize(0, 4ull << 30) == (4ull << 30));
    assert(dx_effective_memsize(256ull << 30, 4096) == DX_MIN_MEMSIZE);
    assert(dx_effective_memsize(0, 4096) == DX_MIN_MEMSIZE);
    assert(dx_effective_memsize(4096, 0) == DX_MIN_MEMSIZE);

    /* DXRUN_CPU_PIN selection */
    {
        uint64_t m_empty[2] = { 0, 0 };
        uint64_t m_one[2] = { 1ull << 3, 0 };
        uint64_t m_four[2] = { 0x0f, 0 };              /* CPUs 0,1,2,3 */
        uint64_t m_sparse[2] = { (1ull << 2) | (1ull << 5), (1ull << 1) | (1ull << 10) }; /* CPUs 2,5,65,74 */
        assert(dx_pick_cpu_pin(NULL, 2, "last") == -1);
        assert(dx_pick_cpu_pin(m_four, 0, "last") == -1);
        assert(dx_pick_cpu_pin(m_four, 2, NULL) == -1);
        assert(dx_pick_cpu_pin(m_four, 2, "") == -1);
        assert(dx_pick_cpu_pin(m_four, 2, "abc") == -1);
        assert(dx_pick_cpu_pin(m_four, 2, "-1") == -1);
        assert(dx_pick_cpu_pin(m_four, 2, "1x") == -1);
        assert(dx_pick_cpu_pin(m_empty, 2, "last") == -1);
        assert(dx_pick_cpu_pin(m_one, 2, "last") == -1);
        assert(dx_pick_cpu_pin(m_one, 2, "0") == -1);
        assert(dx_pick_cpu_pin(m_four, 2, "last") == 3);
        assert(dx_pick_cpu_pin(m_four, 2, "0") == 0);
        assert(dx_pick_cpu_pin(m_four, 2, "3") == 3);
        assert(dx_pick_cpu_pin(m_four, 2, "4") == 0);
        assert(dx_pick_cpu_pin(m_sparse, 2, "last") == 74);
        assert(dx_pick_cpu_pin(m_sparse, 2, "0") == 2);
        assert(dx_pick_cpu_pin(m_sparse, 2, "1") == 5);
        assert(dx_pick_cpu_pin(m_sparse, 2, "2") == 65);
        assert(dx_pick_cpu_pin(m_sparse, 2, "3") == 74);
        assert(dx_pick_cpu_pin(m_sparse, 2, "5") == 5);
    }

    printf("cgroup815_test: ok (cpu.max + memory.max + DXRUN_NCPU + DXRUN_CPU_PIN + clamps ok)\n");
    return 0;
}
