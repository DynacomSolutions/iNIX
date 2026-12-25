#include <dirent.h>
#include <stdio.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>
#include <fcntl.h>
/* 10.INIX-756 (lane756.sh): for each path, lstat and readlink, then follow it (stat, and list the folder or read the file). Exit 1 if any path does not resolve. */
int main(int c, char **v) {
  int bad = 0;
  for (int i = 1; i < c; i++) {
    struct stat l, s; char t[1024]; ssize_t n;
    if (lstat(v[i], &l)) { printf("%s: lstat failed\n", v[i]); bad = 1; continue; }
    n = S_ISLNK(l.st_mode) ? readlink(v[i], t, sizeof t - 1) : -1; t[n > 0 ? n : 0] = 0;
    printf("%s: %s%s%s", v[i], S_ISLNK(l.st_mode) ? "symlink -> " : S_ISDIR(l.st_mode) ? "dir" : "file", t, "");
    if (stat(v[i], &s)) { printf(", follows: unresolved\n"); bad = 1; continue; }
    if (S_ISDIR(s.st_mode)) {
      DIR *d = opendir(v[i]); struct dirent *e; int k = 0; printf(", follows: dir [");
      while (d && (e = readdir(d))) if (e->d_name[0] != '.') printf("%s%s", k++ ? " " : "", e->d_name);
      if (d) closedir(d); printf("]\n");
    } else {
      char b[64] = {0}; int f = open(v[i], O_RDONLY); n = f >= 0 ? read(f, b, 63) : -1; if (f >= 0) close(f);
      if (n > 0 && b[n - 1] == '\n') b[n - 1] = 0; printf(", follows: file %lld bytes \"%s\"\n", (long long)s.st_size, b);
    }
  }
  return bad;
}
