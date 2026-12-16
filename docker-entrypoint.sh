#!/bin/sh
# Ubuntu's xvfb-run merges stderr into stdout. Preserve it for CLI JSON exports.
# Keep the wrapper as a child so its X server readiness signal works without --init.
xvfb-run -a sh -c 'exec suscine "$@" 2>&3' suscine "$@" 3>&2
exit $?
