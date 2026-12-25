#!/bin/bash
# 10.INIX-733: oracle733.sh with the network left alone (Apple's online ticket look-up can answer). Run by xctest-oracle.yml.
MODE=online exec bash "$(dirname "$0")/oracle733.sh"
