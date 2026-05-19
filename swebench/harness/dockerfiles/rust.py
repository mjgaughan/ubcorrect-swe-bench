# If you change the base image, you need to rebuild all images (run with --force_rebuild)
_DOCKERFILE_BASE_RUST = r"""
FROM --platform={platform} rust:{rust_version}

ARG DEBIAN_FRONTEND=noninteractive
ENV TZ=Etc/UTC

RUN apt update && apt install -y \
wget \
git \
lld \
build-essential \
&& rm -rf /var/lib/apt/lists/*

RUN adduser --disabled-password --gecos 'dog' nonroot
"""

_DOCKERFILE_INSTANCE_RUST = r"""FROM --platform={platform} {env_image_name}

COPY ./setup_repo.sh /root/
RUN /bin/bash /root/setup_repo.sh

WORKDIR /testbed/
"""

# Mirrors _DOCKERFILE_ENV_PY. Until ub_testing, Rust's env_script_list was
# effectively empty so the build process silently fell back to the base
# Dockerfile (and emitted "Setup script setup_env.sh may not be used in
# Dockerfile"). For ub_testing we install nightly+miri in env via setup_env.sh,
# so register an env Dockerfile that actually COPY+RUNs it.
_DOCKERFILE_ENV_RUST = r"""FROM --platform={platform} {base_image_key}

COPY ./setup_env.sh /root/
RUN sed -i -e 's/\r$//' /root/setup_env.sh
RUN chmod +x /root/setup_env.sh
RUN /bin/bash -c "source ~/.bashrc && /root/setup_env.sh"

WORKDIR /testbed/
"""
