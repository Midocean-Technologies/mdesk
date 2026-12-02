# Ubuntu 24.04 build + test image for the mDesk agent (Tauri 2 on webkit2gtk-4.1).
# Used by dev/linux-docker.sh; also lists exactly what an Ubuntu build machine needs.
FROM ubuntu:24.04

ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
      build-essential ca-certificates curl file git pkg-config \
      libwebkit2gtk-4.1-dev libgtk-3-dev libayatana-appindicator3-dev librsvg2-dev libxdo-dev libssl-dev \
      libpipewire-0.3-dev libspa-0.2-dev libclang-dev clang \
      libxcb1-dev libxcb-randr0-dev libxrandr-dev libdbus-1-dev libgbm-dev libegl-dev libwayland-dev \
      xvfb openbox xterm x11-apps x11-utils xdotool dbus-x11 \
      nodejs npm python3 \
    && rm -rf /var/lib/apt/lists/*

# Rust (official installer, minimal profile).
RUN curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh -s -- -y --profile minimal --default-toolchain stable
ENV PATH=/root/.cargo/bin:$PATH \
    CARGO_TARGET_DIR=/target

WORKDIR /src
