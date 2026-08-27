# syntax=docker/dockerfile:1.7
FROM ubuntu:24.04@sha256:4fbb8e6a8395de5a7550b33509421a2bafbc0aab6c06ba2cef9ebffbc7092d90 AS tools
SHELL ["/bin/bash", "-o", "pipefail", "-c"]

ARG DEBIAN_FRONTEND=noninteractive
ARG OSS_CAD_RELEASE=2026-07-31
ARG OSS_CAD_SHA256_AMD64=33021ebb5b9cea4350d67ff8b826e70ae89f04f159aef35a6ef909ff9967e013
ARG OSS_CAD_SHA256_ARM64=05695d85e2b965c9fa8cc59ecd167d4d57aa6029d58a645cf55b77c3b9184aa3
ARG CIRCT_RELEASE=1.154.0
ARG CIRCT_SHA256_AMD64=2e3ed6051c43773b002c88c1172cb71f1430b71106835e6b4b5d5b631569fe28
ARG CIRCT_SOURCES_SHA256=77fddafcadf5a806b5e12d204ff6099377d80a680bb1884b5fc907bfcb1ae1c4
ARG VERIBLE_RELEASE=v0.0-4084-gf3e4d98b
ARG VERIBLE_SHA256_AMD64=9f9be876fd9242274ac43f8c379a888aaa85fd99493783d0293b07474e2ccc67
ARG VERIBLE_SHA256_ARM64=d8dda23ba884f75042c77bae2205f0d74ae9df472d00948e8d0122906cea87fd
ARG ACTIONLINT_RELEASE=1.7.12
ARG ACTIONLINT_SHA256_AMD64=8aca8db96f1b94770f1b0d72b6dddcb1ebb8123cb3712530b08cc387b349a3d8
ARG ACTIONLINT_SHA256_ARM64=325e971b6ba9bfa504672e29be93c24981eeb1c07576d730e9f7c8805afff0c6
ARG NODE_RELEASE=22.23.2
ARG NODE_SHA256_AMD64=d60acfe00a2932254bb0ad20e01b0d74397a0875595de719654b214f4b03f307
ARG NODE_SHA256_ARM64=fff4078c5def658577f92c88db7db3bc0072924bfb93fe52c1e744a54e94abb8

RUN sed -i '/^path-exclude=\/usr\/share\/man\/\*$/d' /etc/dpkg/dpkg.cfg.d/excludes && \
    apt-get update && apt-get install -y --no-install-recommends \
      ca-certificates clang clang-tools cmake curl g++ git gzip libedit2 libffi-dev libffi8 \
      libtinfo6 libxml2 libxml2-dev libz3-4 libz3-dev libzstd1 lld ninja-build pkg-config \
      python3 xz-utils zlib1g zlib1g-dev && rm -rf /var/lib/apt/lists/*

RUN arch="$(dpkg --print-architecture)" && \
    case "$arch" in amd64) package=x64; checksum="$OSS_CAD_SHA256_AMD64" ;; \
      arm64) package=arm64; checksum="$OSS_CAD_SHA256_ARM64" ;; \
      *) echo "unsupported architecture: $arch" >&2; exit 2 ;; esac && \
    archive="oss-cad-suite-linux-${package}-${OSS_CAD_RELEASE//-/}.tgz" && \
    curl -fsSL "https://github.com/YosysHQ/oss-cad-suite-build/releases/download/${OSS_CAD_RELEASE}/${archive}" -o /tmp/oss.tgz && \
    echo "$checksum  /tmp/oss.tgz" | sha256sum -c - && tar -xzf /tmp/oss.tgz -C /opt && rm /tmp/oss.tgz

RUN arch="$(dpkg --print-architecture)" && mkdir -p /opt/circt/bin && \
    if [[ "$arch" == amd64 ]]; then \
      curl -fsSL "https://github.com/llvm/circt/releases/download/firtool-${CIRCT_RELEASE}/circt-full-shared-linux-x64.tar.gz" -o /tmp/circt.tgz && \
      echo "$CIRCT_SHA256_AMD64  /tmp/circt.tgz" | sha256sum -c - && \
      tar -xzf /tmp/circt.tgz -C /opt/circt --strip-components=1; \
    elif [[ "$arch" == arm64 ]]; then \
      curl -fsSL "https://github.com/llvm/circt/releases/download/firtool-${CIRCT_RELEASE}/circt-full-sources.tar.gz" -o /tmp/circt.tgz && \
      echo "$CIRCT_SOURCES_SHA256  /tmp/circt.tgz" | sha256sum -c - && \
      mkdir -p /tmp/circt-src && tar -xzf /tmp/circt.tgz -C /tmp/circt-src && \
      cmake -G Ninja -S /tmp/circt-src/llvm/llvm -B /tmp/circt-build \
        -DCMAKE_BUILD_TYPE=Release -DCMAKE_C_COMPILER=clang -DCMAKE_CXX_COMPILER=clang++ \
        -DCMAKE_INSTALL_PREFIX=/opt/circt -DBUILD_SHARED_LIBS=OFF \
        -DLLVM_ENABLE_PROJECTS=mlir -DLLVM_EXTERNAL_PROJECTS=circt \
        -DLLVM_EXTERNAL_CIRCT_SOURCE_DIR=/tmp/circt-src -DLLVM_TARGETS_TO_BUILD=host \
        -DLLVM_BUILD_TOOLS=ON -DLLVM_BUILD_EXAMPLES=OFF -DLLVM_INSTALL_UTILS=ON \
        -DLLVM_ENABLE_ASSERTIONS=OFF \
        -DLLVM_INCLUDE_TESTS=OFF -DMLIR_INCLUDE_TESTS=OFF -DLLVM_ENABLE_Z3_SOLVER=ON \
        -DCIRCT_INCLUDE_TESTS=OFF -DCIRCT_INCLUDE_EXAMPLES=OFF -DCIRCT_SLANG_FRONTEND_ENABLED=ON \
        -DVERILATOR_DISABLE=ON -DVIVADO_DISABLE=ON -DLLVM_ENABLE_ZSTD=OFF \
        -DLLVM_ENABLE_TERMINFO=OFF -DLLVM_ENABLE_LIBEDIT=OFF -DLLVM_ENABLE_LLD=ON \
        -DLLVM_PARALLEL_COMPILE_JOBS=2 -DLLVM_PARALLEL_LINK_JOBS=1 -DLLVM_RAM_PER_COMPILE_JOB=4096 && \
      cmake --build /tmp/circt-build \
        --target install-circt-verilog install-firtool --parallel 2; \
    else echo "unsupported architecture: $arch" >&2; exit 2; fi && \
    rm -rf /tmp/circt.tgz /tmp/circt-src /tmp/circt-build /opt/circt/include /opt/circt/lib/cmake && \
    find /opt/circt -type f \( -name '*.a' -o -name '*.la' \) -delete

RUN arch="$(dpkg --print-architecture)" && \
    case "$arch" in amd64) package=x86_64; checksum="$VERIBLE_SHA256_AMD64" ;; \
      arm64) package=arm64; checksum="$VERIBLE_SHA256_ARM64" ;; \
      *) echo "unsupported architecture: $arch" >&2; exit 2 ;; esac && \
    archive="verible-${VERIBLE_RELEASE}-linux-static-${package}.tar.gz" && \
    curl -fsSL "https://github.com/chipsalliance/verible/releases/download/${VERIBLE_RELEASE}/${archive}" -o /tmp/verible.tgz && \
    echo "$checksum  /tmp/verible.tgz" | sha256sum -c - && \
    mkdir -p /opt/verible && tar -xzf /tmp/verible.tgz -C /opt/verible --strip-components=1 && \
    chmod 0755 /opt/verible/bin && rm /tmp/verible.tgz

RUN arch="$(dpkg --print-architecture)" && \
    case "$arch" in amd64) package=amd64; checksum="$ACTIONLINT_SHA256_AMD64" ;; \
      arm64) package=arm64; checksum="$ACTIONLINT_SHA256_ARM64" ;; \
      *) echo "unsupported architecture: $arch" >&2; exit 2 ;; esac && \
    archive="actionlint_${ACTIONLINT_RELEASE}_linux_${package}.tar.gz" && \
    curl -fsSL "https://github.com/rhysd/actionlint/releases/download/v${ACTIONLINT_RELEASE}/${archive}" -o /tmp/actionlint.tgz && \
    echo "$checksum  /tmp/actionlint.tgz" | sha256sum -c - && \
    mkdir -p /opt/actionlint/bin && tar -xzf /tmp/actionlint.tgz -C /opt/actionlint/bin actionlint && \
    chmod 0755 /opt/actionlint/bin/actionlint && rm /tmp/actionlint.tgz

RUN arch="$(dpkg --print-architecture)" && \
    case "$arch" in amd64) package=x64; checksum="$NODE_SHA256_AMD64" ;; \
      arm64) package=arm64; checksum="$NODE_SHA256_ARM64" ;; \
      *) echo "unsupported architecture: $arch" >&2; exit 2 ;; esac && \
    archive="node-v${NODE_RELEASE}-linux-${package}.tar.xz" && \
    curl -fsSL "https://nodejs.org/dist/v${NODE_RELEASE}/${archive}" -o /tmp/node.tar.xz && \
    echo "$checksum  /tmp/node.tar.xz" | sha256sum -c - && \
    mkdir -p /opt/node && tar -xJf /tmp/node.tar.xz -C /opt/node --strip-components=1 && \
    test "$(/opt/node/bin/node --version)" = "v${NODE_RELEASE}" && rm /tmp/node.tar.xz

FROM ghcr.io/librelane/librelane:3.0.5@sha256:ecabd075d0ddf6a2bd1cd4a32109c7dbb861ec007f7e4e423a9a081f8d23b8e2 AS librelane
RUN cairo="$(dirname "$(find /nix -name libcairo.so.2 -print -quit)")" && \
    printenv | grep -vE '^(HOME|HOSTNAME|PWD|OLDPWD|SHLVL|_|TERM|LD_LIBRARY_PATH)=' > /librelane.env && \
    echo "LD_LIBRARY_PATH=${cairo}" >> /librelane.env

FROM ubuntu:24.04@sha256:4fbb8e6a8395de5a7550b33509421a2bafbc0aab6c06ba2cef9ebffbc7092d90
SHELL ["/bin/bash", "-o", "pipefail", "-c"]

ARG DEBIAN_FRONTEND=noninteractive
ENV TT_OSS_CAD_RELEASE=2026-07-31 TT_CIRCT_RELEASE=1.154.0
RUN sed -i '/^path-exclude=\/usr\/share\/man\/\*$/d' /etc/dpkg/dpkg.cfg.d/excludes && \
    apt-get update && apt-get install -y --no-install-recommends \
      ca-certificates cmake curl g++ git libcairo2 libcurl4-openssl-dev libedit2 libexpat1-dev libffi8 libpng-dev libqhull-dev librsvg2-bin libtinfo6 libxml2 libz3-4 libzstd1 make pngquant \
      python3 python3-dev python3-pip python3-venv z3 zlib1g zlib1g-dev && \
    groupadd --system nixbld && \
    for user in nixbld{1..4}; do \
      useradd --system --no-create-home --home-dir /var/empty --shell /usr/sbin/nologin \
        --gid nogroup --groups nixbld "$user"; \
    done && \
    rm -rf /var/lib/apt/lists/*
COPY --from=tools /opt/oss-cad-suite /opt/oss-cad-suite
COPY --from=tools /opt/circt /opt/circt
COPY --from=tools /opt/verible /opt/verible
COPY --from=tools /opt/actionlint /opt/actionlint
COPY --from=tools /opt/node /opt/node

# OSS CAD Suite carries a private libc/loader and resolves it through RPATH; adding
# its lib directory globally makes unrelated programs load the wrong libc.
ENV PATH=/opt/node/bin:/opt/actionlint/bin:/opt/circt/bin:/opt/verible/bin:/opt/oss-cad-suite/bin:${PATH} \
    LD_LIBRARY_PATH=/opt/circt/lib:/opt/circt/lib/x86_64-unknown-linux-gnu:/opt/circt/lib/aarch64-unknown-linux-gnu
RUN yosys -V && nextpnr-ice40 --version && iverilog -V && verilator --version && slang --version && \
    verible-verilog-syntax --version && verible-verilog-format --version && eqy --version && \
    sby --version && bitwuzla --version && command -v icepack && command -v iceunpack && \
    make --version && g++ --version && test "$(node --version)" = v22.23.2 && \
    actionlint -version && circt-verilog --version && firtool --version

COPY --from=librelane /nix /nix
COPY --from=librelane /librelane.env /opt/librelane/env
RUN llpath="$(sed -n 's/^PATH=//p' /opt/librelane/env)" && export PATH="${llpath}:${PATH}" && \
    export LD_LIBRARY_PATH="$(sed -n 's/^LD_LIBRARY_PATH=//p' /opt/librelane/env)" && \
    python3 -m venv --without-pip --system-site-packages /opt/py && \
    /usr/bin/python3 -m venv --without-pip /opt/tt-py && /usr/bin/python3 -m venv --without-pip /opt/precheck-py && \
    curl -fsSLo /tmp/p https://bootstrap.pypa.io/pip/zipapp/pip-26.2.1.pyz && git clone https://github.com/TinyTapeout/tt-support-tools /opt/tt && git -C /opt/tt checkout ff75e344cd8b65c744081e3719e0cb926203eb57 && \
    grep -vE '^(cffi|numpy|matplotlib|gdstk|klayout)==' /opt/tt/requirements.txt > /tmp/req.txt && \
    python3 /tmp/p --python /opt/py install --ignore-installed --no-cache-dir -r /tmp/req.txt && \
    python3 /tmp/p --python /opt/tt-py install --no-cache-dir -r /opt/tt/requirements.txt && \
    python3 /tmp/p --python /opt/precheck-py install --no-cache-dir -r /opt/tt/precheck/requirements.txt && \
    mkdir -p /opt/precheck-tools/bin && \
    nix-shell --pure /opt/tt/precheck/default.nix --run 'klayout_path="$(command -v klayout)" && magic_path="$(command -v magic)" && test -x "$klayout_path" && test -x "$magic_path" && ln -s "$klayout_path" /opt/precheck-tools/bin/klayout && ln -s "$magic_path" /opt/precheck-tools/bin/magic' && \
    sed -i 's#^PATH=#PATH=/opt/py/bin:#' /opt/librelane/env && rm -f /tmp/p /tmp/req.txt && \
    /opt/py/bin/python3 -c 'import klayout.db, cairosvg, chevron, git, yaml' && \
    /opt/tt-py/bin/python3 -c 'import cairosvg, gdstk, klayout.db, matplotlib' && \
    /opt/precheck-py/bin/python3 -c 'import gdstk, klayout.db, yaml' && \
    /opt/precheck-tools/bin/klayout -v && /opt/precheck-tools/bin/magic --version
WORKDIR /workspace
