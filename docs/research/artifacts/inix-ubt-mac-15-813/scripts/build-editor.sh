# build the Hello program; extra UBT args via "$@"
W=<data-dir>/scratch/20261206-ubt-mac
exec sh $W/scripts/ubt.sh 3000 HelloEditor Mac Development -Project=$W/proj/Hello/Hello.uproject -architecture=arm64 -NoUBA -NoMutex -NoXGE -Verbose "$@"
