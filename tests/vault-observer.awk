# SPDX-License-Identifier: GPL-3.0-or-later
# One serial L2 preparation per input stream, in the VM only.
# Session and attempt labels and the two final barriers must come from
# the producer. Anonymous memlog events cannot supply them.
BEGIN {
    split("model-reserve model-primary disk-primary disk-reserve", order)
    phase = 1
    state = "start"
}
function invalid() { lost = 1 }
NR == 1 {
    if (NF != 2 || $1 != "begin" || $2 !~ /^[1-9][0-9]*$/) invalid()
    session = "id-" $2
    next
}
("id-" $1) != session { invalid(); next }
NF == 2 && ($2 == "deadline" || $2 == "stop") {
    # Never signal a writer. Block new admissions, continue observing.
    if (drained) invalid()
    next
}
NF == 2 && $2 == "sealed" && outcome && !sealed { sealed = 1; next }
NF == 2 && $2 == "drained" && sealed && !drained { drained = 1; next }
outcome { invalid(); next }
NF == 2 && $2 == "success" && phase == 5 { outcome = "success"; next }
NF == 2 && $2 == "failure" && state == "rejected" { outcome = "failure"; next }
NF != 4 || phase > 4 || $3 != order[phase] || $2 !~ /^[1-9][0-9]*$/ { invalid(); next }
$4 == "start" && (state == "start" || state == "rejected") && $2 == attempt+1 {
    attempt++
    state = "pending"
    next
}
$2 != attempt { invalid(); next }
# Only an explicit no-effect rejection can precede a serial retry.
state == "pending" && $4 == "rejected" { state = "rejected"; next }
state == "pending" && $4 == (phase <= 2 ? "driver-ok" : "sync-ok") {
    state = "returned"
    next
}
state == "returned" && $4 == (phase <= 2 ? "ta-ok" : "readback-ok") {
    phase++
    state = "start"
    next
}
{ invalid() }
END {
    if (lost || !drained) print "hold"
    else print "close-" outcome
}
