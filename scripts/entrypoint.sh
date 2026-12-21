#!/bin/sh
set -eu
# Cap inherited four-thread settings when Watchtower recreates an older stack.
case "${SAL0_THREADS:-3}" in 1|2|3) ;; *) SAL0_THREADS=3 ;; esac
export SAL0_THREADS="${SAL0_THREADS:-3}"
export OMP_NUM_THREADS="$SAL0_THREADS" MKL_NUM_THREADS="$SAL0_THREADS" OPENBLAS_NUM_THREADS="$SAL0_THREADS"
if [ "$(id -u)" = "0" ]; then
  mkdir -p /data
  chown sal0:sal0 /data
  exec gosu sal0 "$@"
fi
exec "$@"

