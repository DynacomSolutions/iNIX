/* 7.INIX-510: when does Xcode 27 emit FEAT_CPA `addpt` for arm64e.x1? One function per pointer-arithmetic shape; compare Xcode's otool -tv with the patched clang's. */
typedef long L; typedef struct { L a, b, c; char d[8]; } S;
extern void use(void *); extern void usel(L);
char *p_ret(char *p, L n) { return p + n; }
L *p_ret_idx(L *a, L i) { return a + i; }
L ld_idx_c(L *a, L i) { return a[i + 3]; }
L ld_idx(L *a, L i) { return a[i]; }
void st_idx(L *a, L i, L v) { a[i] = v; }
char ld_char(char *p, L n) { return *(p + n); }
void arg_idx(L *a, L i) { use(&a[i]); }
void arg_field(S *s) { use(&s->c); }
void arg_field_idx(S *s, L i) { use(&s[i].c); }
L ld_field_idx(S *s, L i) { return s[i].b; }
L ld_twice(L *a, L i) { L *q = a + i; return q[0] + q[1]; }
L ld_ret_both(L *a, L i, L **o) { L *q = a + i; *o = q; return *q; }
L sum(L *a, L n) { L s = 0; for (L i = 0; i < n; i++) s += a[i]; return s; }
void fill(char *p, L n) { for (L i = 0; i < n; i++) p[i] = (char)i; }
L ld_2d(L (*m)[8], L i, L j) { return m[i][j]; }
int cmp_end(char *p, L n, char *e) { return p + n < e; }
L diff(char *p, char *q) { return q - p; }
void st_ptr(char **g, char *p, L n) { *g = p + n; }
L ld_mixed(char *p, L n) { return *(L *)(p + n * 4 + 8); }
char *sel(char *p, L n, char *q, int c) { return c ? p + n : q; }
void mem_call(char *p, L n, char *src) { __builtin_memcpy(p + n, src, 16); }
