#!/bin/sh
set -eu
for run in 1 2 3; do
    fio --output-format=json /profile/pilot.fio
done
