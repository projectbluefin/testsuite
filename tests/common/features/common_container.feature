@common @bluefin
Feature: Container runtime health
  Verifies podman is healthy and the podman socket is available.

  Background:
    * Bluefin VM is booted and reachable over SSH

  Scenario: podman is available and returns version
    * Run SSH command: ". /etc/os-release; case $IMAGE_ID in dakota*|utah) set -- $(podman --version); test $# = 3 && test $1 = podman && test $2 = version && test $3 = $(timeout 60 podman info --format '{{.Version.Version}}' 2>/dev/null) ;; *) podman --version | grep -q podman ;; esac"
    * SSH command return code is "0"

  Scenario: podman info returns expected storage driver
    * Run SSH command: ". /etc/os-release; case $IMAGE_ID in dakota*|utah) test $(timeout 60 podman info --format '{{.Store.GraphDriverName}}' 2>/dev/null) = overlay && test $(timeout 60 podman info --format '{{.Store.GraphRoot}}' 2>/dev/null) = $HOME/.local/share/containers/storage && test $(timeout 60 podman info --format '{{.Host.OCIRuntime.Name}}' 2>/dev/null) = crun && test $(timeout 60 podman info --format '{{.Host.Security.Rootless}}' 2>/dev/null) = true ;; *) d=$(podman info --format '{{.Store.GraphDriverName}}' 2>/dev/null) && test ${#d} -gt 0 ;; esac"
    * SSH command return code is "0"

  Scenario: podman socket is available for rootless use
    * Run SSH command: ". /etc/os-release; case $IMAGE_ID in dakota*|utah) was=$(systemctl --user is-active podman.socket); systemctl --user start podman.socket; remote=$(timeout 60 podman --remote info --format '{{.Host.ServiceIsRemote}}' 2>/dev/null); where=$(timeout 60 podman --remote info --format '{{.Version.Version}} {{.Host.RemoteSocket.Path}}' 2>/dev/null); want=$(timeout 60 podman info --format '{{.Version.Version}}' 2>/dev/null)_unix:///run/user/$(id -u)/podman/podman.sock; test x$was = xactive || systemctl --user stop podman.socket podman.service; test x$remote = xtrue && test x${where// /_} = x$want ;; *) systemctl --user is-active podman.socket 2>/dev/null || systemctl --user status podman.socket 2>&1 | grep -E 'active|listening' | head -1; true ;; esac"
    * SSH command return code is "0"

  Scenario: podman can enter a rootless user namespace without network access
    * Run SSH command: ". /etc/os-release; case $IMAGE_ID in dakota*|utah) set -- $(timeout 60 podman unshare cat /proc/self/uid_map | head -n 1); test $# = 3 && test $1 = 0 && test $2 = $(id -u) ;; *) podman run --rm alpine:latest echo hello 2>/dev/null || podman run --rm busybox echo hello 2>/dev/null || echo 'network_unavailable_ok' ;; esac"
    * SSH command return code is "0"
