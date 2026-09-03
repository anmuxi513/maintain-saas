# CentOS 7 本地复现环境（方案 A：Docker 容器）
# 参照服务器：121.5.114.184:22222（CentOS Linux 7 (Core)，Docker 20.10.17）

# 基于官方 centos:7 镜像
FROM centos:7

# 与服务器一致的时区
ENV TZ=Asia/Shanghai

# CentOS 7 已 EOL，官方源失效，配置多镜像冗余源（中科大/阿里云/清华）
RUN printf '[base]\nname=CentOS-7 - Base\nbaseurl=http://mirrors.ustc.edu.cn/centos-vault/7.9.2009/os/x86_64/\n        http://mirrors.aliyun.com/centos-vault/7.9.2009/os/x86_64/\n        https://mirrors.tuna.tsinghua.edu.cn/centos-vault/7.9.2009/os/x86_64/\ngpgcheck=0\nenabled=1\n\n[updates]\nname=CentOS-7 - Updates\nbaseurl=http://mirrors.ustc.edu.cn/centos-vault/7.9.2009/updates/x86_64/\n        http://mirrors.aliyun.com/centos-vault/7.9.2009/updates/x86_64/\n        https://mirrors.tuna.tsinghua.edu.cn/centos-vault/7.9.2009/updates/x86_64/\ngpgcheck=0\nenabled=1\n\n[extras]\nname=CentOS-7 - Extras\nbaseurl=http://mirrors.ustc.edu.cn/centos-vault/7.9.2009/extras/x86_64/\n        http://mirrors.aliyun.com/centos-vault/7.9.2009/extras/x86_64/\n        https://mirrors.tuna.tsinghua.edu.cn/centos-vault/7.9.2009/extras/x86_64/\ngpgcheck=0\nenabled=1\n' > /etc/yum.repos.d/CentOS-Base.repo \
    && rm -f /etc/yum.repos.d/CentOS-CR.repo /etc/yum.repos.d/CentOS-Debuginfo.repo /etc/yum.repos.d/CentOS-Media.repo /etc/yum.repos.d/CentOS-Sources.repo /etc/yum.repos.d/CentOS-Vault.repo /etc/yum.repos.d/CentOS-fasttrack.repo /etc/yum.repos.d/*.repo.bak

# 基本工具（与服务器软件栈对齐）
RUN yum install -y --setopt=retries=10 --setopt=timeout=60 \
        sudo \
        which \
        vim-minimal \
        net-tools \
        curl \
        wget \
        tar \
        gzip \
        git \
        python3 \
    && yum clean all \
    && ln -sf /usr/share/zoneinfo/Asia/Shanghai /etc/localtime

# 创建与服务器一致的普通用户 easyits（uid=1000 gid=1000，属于 docker 组 gid=992）
RUN groupadd -g 1000 easyits \
    && groupadd -g 992 docker \
    && useradd -m -u 1000 -g 1000 -G 992 -s /bin/bash easyits \
    && echo "easyits ALL=(ALL) NOPASSWD:ALL" >> /etc/sudoers

# 与服务器一致：Python 3.6.8 为默认 python3
RUN python3 --version

USER easyits
WORKDIR /home/easyits
CMD ["/bin/bash"]
