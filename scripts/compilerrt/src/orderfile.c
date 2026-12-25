/* INIX-152: direct use of the Apple-only order-file API of the profile runtime. */
int __llvm_orderfile_dump(void);
int main(void) { return __llvm_orderfile_dump(); }
