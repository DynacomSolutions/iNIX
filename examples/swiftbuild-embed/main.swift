import Fw

// 3.INIX-190 fixture: the app calls an embedded Swift framework. With -DASYNC the app itself uses Swift concurrency (top-level await), which links
// libswift_Concurrency.dylib (back-deployed on iOS 17); the framework and the app extension do the same under their own -DASYNC. CopySwiftLibs must embed the
// library once, in the app's Frameworks folder, whichever of the three reaches it.
#if ASYNC
print(await Task { fwAnswer() }.value)
#else
print(fwAnswer())
#endif
