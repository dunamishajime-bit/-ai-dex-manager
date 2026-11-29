# Remaining four selected exit-helper accounting fixture

This regression invokes the existing PENGU SHORT V20 timed stop, Q102
HIGH_VOL SHORT staged profit floor, IDLE confirmed-M5 profit trail and
V52 V50 basis-convergence decision. The V52 fixture extracts pinned source
methods without invoking a runtime constructor or venue client.
All four modeled exits are reconciled with one synthetic accounting tape
under 10/30bps; independent terminal balance expectations match.
Entry times, quantities, intervening marks, zero funding, PENGU modeled
close and V52 mapped exit time/price are explicit fixture assumptions.
No real-market entry signals, full route coverage, partial fill lifecycle,
full seven-runner shared-market simulation or signed account MTM is proved.
Together with the separate three-exit fixture, each of the seven runner
labels now has a selected exit-helper-to-accounting regression, not a
complete portfolio BT or authority to operate any runner.
