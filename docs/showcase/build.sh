#!/bin/sh
# Builds showcase.pdf and showcase.synctex.gz from main.tex and sections/.
# Twice: the outline, the cross-references and the title band all read
# what the first run wrote into the .aux and .out files.
#
# SyncTeX stores absolute paths, so the .synctex.gz is only right for the
# folder it was built in. It is not committed: run this script in the
# folder the PDF is opened from before using SyncTeX.
set -eu
cd "$(dirname "$0")"

# 2024-01-01T00:00:00Z: no clock in the output (see also \pdfinfoomitdate
# and \pdftrailerid in main.tex).
SOURCE_DATE_EPOCH=1704067200
FORCE_SOURCE_DATE=1
export SOURCE_DATE_EPOCH FORCE_SOURCE_DATE

for run in 1 2; do
    pdflatex -synctex=1 -interaction=nonstopmode -halt-on-error \
        -jobname=showcase main.tex > /dev/null || {
        tail -n 40 showcase.log
        exit 1
    }
done

rm -f showcase.aux showcase.out showcase.log
echo "built $(pwd)/showcase.pdf"
