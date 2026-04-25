// Synthetic fixture for analyze_scalar tests. Has obvious scalar overhead patterns.
#pragma once

inline void calc_offset(int* base, int n, int stride) {
    for (int i = 0; i < n; ++i) {
        for (int j = 0; j < n; ++j) {
            int off = base[0] + i * stride + j * 4;
            int off2 = base[0] + i * stride + j * 4 + 8;
            if (i < n - 1) {
                base[off] = base[off2] + i;
            }
            if (j < tail) {
                SyncAll();
                WaitFlag(0);
            }
        }
    }
}

inline void simple_sum(int* x, int n) {
    int s = 0;
    for (int i = 0; i < n; ++i) {
        s += x[i];
    }
}
