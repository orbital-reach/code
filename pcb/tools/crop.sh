#!/bin/bash
# crop.sh PDF OUTPREFIX X0mm Y0mm Wmm Hmm [dpi]
dpi=${7:-200}
px() { python3 -c "print(int(round($1*$dpi/25.4)))"; }
pdftoppm -r $dpi -png -singlefile -x $(px $3) -y $(px $4) -W $(px $5) -H $(px $6) "$1" "$2"
