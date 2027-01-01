#!/bin/sh
set -eu
for _ in 1 2 3; do
    fio --output-format=json /profile/pilot.fio
done
