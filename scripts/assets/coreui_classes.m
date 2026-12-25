// List the Objective-C classes of CoreUI (and AssetCatalogFoundation, CoreThemeDefinition when present) whose name matches a pattern, with their methods (7.INIX-239). macOS only.
//   clang -fobjc-arc -framework Foundation -o coreui_classes scripts/assets/coreui_classes.m && ./coreui_classes Blur Radios Compress
#import <Foundation/Foundation.h>
#import <dlfcn.h>
#import <objc/runtime.h>

int main(int argc, char **argv) {
    @autoreleasepool {
        const char *libs[] = {"/System/Library/PrivateFrameworks/CoreUI.framework/CoreUI", "/System/Library/PrivateFrameworks/CoreThemeDefinition.framework/CoreThemeDefinition",
                              "/Applications/Xcode_26.app/Contents/SharedFrameworks/CoreThemeDefinition.framework/CoreThemeDefinition", "/Applications/Xcode_26.app/Contents/SharedFrameworks/AssetCatalogFoundation.framework/AssetCatalogFoundation"};
        for (int i = 0; i < 4; i++) printf("dlopen %s %s\n", libs[i], dlopen(libs[i], RTLD_NOW) ? "ok" : dlerror());
        unsigned n = 0; Class *all = objc_copyClassList(&n);
        for (unsigned i = 0; i < n; i++) {
            const char *name = class_getName(all[i]); BOOL hit = NO;
            for (int a = 1; a < argc; a++) if (strcasestr(name, argv[a])) hit = YES;
            if (!hit) continue;
            printf("CLASS %s : %s image %s\n", name, class_getSuperclass(all[i]) ? class_getName(class_getSuperclass(all[i])) : "-", class_getImageName(all[i]) ?: "-");
            for (int meta = 0; meta < 2; meta++) {
                unsigned m = 0; Method *ms = class_copyMethodList(meta ? object_getClass(all[i]) : all[i], &m);
                for (unsigned j = 0; j < m; j++) printf("  %c %s %s\n", meta ? '+' : '-', sel_getName(method_getName(ms[j])), method_getTypeEncoding(ms[j]));
                free(ms);
            }
        }
        free(all);
    }
    return 0;
}
