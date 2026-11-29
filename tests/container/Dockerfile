# A stand-in for a fresh Jarvis Labs CPU VM: Ubuntu 24.04 booted with systemd,
# so the role scripts run exactly as they do on Host-CPU.
FROM ubuntu:24.04
RUN apt-get update -q \
    && DEBIAN_FRONTEND=noninteractive apt-get install -y -q --no-install-recommends \
        systemd systemd-sysv dbus sudo iproute2 ca-certificates \
    && rm -rf /var/lib/apt/lists/*
STOPSIGNAL SIGRTMIN+3
CMD ["/sbin/init"]
