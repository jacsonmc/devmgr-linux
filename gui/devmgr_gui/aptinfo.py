# SPDX-License-Identifier: LGPL-2.1-only
"""Consulta aos pacotes do APT, sem privilégios."""
from __future__ import annotations

import fnmatch
import glob
import re
import subprocess
import tempfile
from dataclasses import dataclass, field

from devmgr_core import distro, vendor as vd
from devmgr_core.catalog import NVIDIA_KERNELS
from devmgr_core.validate import BACKPORTS, COMPONENTS, parse_apt_changes

from .hardware import SBIN_ENV

RE_DRIVERISH = re.compile(r"(-dkms$|^firmware-|-driver$|-modules?$|^nvidia-)")


@dataclass
class PkgVersion:
    version: str
    release: str = ""        # nome da suite no APT (trixie-backports)
    origin: str = "Debian"   # "Debian 13", "backports", "NVIDIA"…
    component: str = ""


@dataclass
class PkgInfo:
    name: str
    installed: str = ""
    candidate: str = ""
    component: str = ""
    versions: list[PkgVersion] = field(default_factory=list)   # da mais nova à mais antiga


@dataclass
class Source:
    name: str            # componente do Debian, fabricante ou repositório
    kind: str            # "component", "vendor" ou "repo"
    enabled: bool
    managed: bool        # criado por este aplicativo (dá para desligar aqui)
    detail: str = ""
    drivers: list[PkgInfo] = field(default_factory=list)


def _source(records, raw) -> str:
    """Pacote-fonte da versão instalada."""
    records.lookup(raw.current_ver.file_list[0])
    return records.source_pkg or raw.name


def _modaliases(version) -> str:
    """O campo Modaliases de um pacote, ou "" se o cadastro dele não for UTF-8."""
    try:
        return version.record.get("Modaliases", "")
    except UnicodeDecodeError:     # visto na loja do Deepin: não pode derrubar o resto
        return ""


def own_origin(system: distro.Distro, origin: str) -> bool:
    """Se a origem é do Debian, da distribuição em uso ou da base dela.

    Cobre os nomes vistos nos sistemas: "Ubuntu", "UbuntuESM", "linuxmint", "Zorin OS",
    "Linux Deepin", "Uos" e os PPAs da própria derivada ("LP-PPA-zorinos-apps").
    """
    name = origin.lower()
    if name.startswith("lp-ppa-"):
        # Só os PPAs de uma derivada; no Ubuntu, um PPA é sempre um repositório extra.
        return bool(system.base) and system.id != system.base \
            and name.removeprefix("lp-ppa-").startswith(system.id.lower())
    names = tuple(x for x in ("debian", system.id.lower(), system.base) if x)
    if system.id == "deepin":
        names += ("uos",)     # a loja de aplicativos que já vem no sistema (UnionTech)
    return name.removeprefix("linux ").startswith(names)


def _versions(pkg) -> list[PkgVersion]:
    out = []
    for ver in sorted(pkg.versions, reverse=True):
        o = next((x for x in ver.origins if x.site), None)
        if not o:                    # só existe no disco: já não está em repositório
            if ver == pkg.installed:
                out.append(PkgVersion(ver.version, "", "instalada"))
            continue
        back = o.archive.endswith("backports")
        name = "backports" if back else "Debian 13" if o.origin == "Debian" else o.origin
        out.append(PkgVersion(ver.version, o.archive if back else "", name, o.component))
    return out


class AptInfo:
    """Fotografia do APT: versões, componentes ativos e repositórios extras."""

    def __init__(self, wanted: list[str], modaliases: list[str]):
        self.packages: dict[str, PkgInfo] = {}
        self.distro = distro.detect()
        self.debian = self.distro.is_debian
        self.modalias: dict[str, list[str]] = {}    # pacote -> modaliases que atende
        self.backports = False
        self.mesa: list[str] = []        # binários do Mesa instalados
        self.vendors = {k: vd.active_version(x) for k, x in vd.VENDORS.items()}
        self.nvidia: list[str] = []      # tudo o que está instalado do driver da NVIDIA
        self.components: set[str] = set()
        self.repos: dict[str, Source] = {}
        self.error = ""
        try:
            self._load(wanted, modaliases)
        except Exception as e:  # noqa: BLE001 - sem o APT a janela ainda abre
            self.error = str(e)

    def _load(self, wanted: list[str], modaliases: list[str]) -> None:
        import apt
        import apt_pkg
        cache = apt.Cache()
        for name in wanted:
            if name in cache:
                self.packages[name] = self._info(cache[name])
        for pkgfile in cache._cache.file_list:
            if pkgfile.origin == "Debian Backports":
                self.backports = True
            elif pkgfile.origin == "Debian" and pkgfile.component:
                self.components.add(pkgfile.component)
        if not self.debian:
            # Nas derivadas os repositórios são os dela: nada a ativar por aqui.
            self.components = set(COMPONENTS)
        records = apt_pkg.PackageRecords(cache._cache)
        extra = {f.id for f in cache._cache.file_list
                 if f.site and not own_origin(self.distro, f.origin) and not f.not_source}
        names = []
        # O laço usa a API de baixo nível: são dezenas de milhares de pacotes.
        for raw in cache._cache.packages:
            if raw.current_ver:
                source = _source(records, raw)
                if "nvidia" in source:
                    self.nvidia.append(raw.get_fullname(True))
                elif source == "mesa":
                    self.mesa.append(raw.get_fullname(True))
            if any(f.id in extra for ver in raw.version_list for f, _i in ver.file_list):
                names.append(raw.get_fullname(True))
        for name in names:
            pkg = cache[name] if name in cache else None
            cand = pkg.candidate if pkg else None
            origin = next((o for o in cand.origins
                           if o.site and not own_origin(self.distro, o.origin)),
                          None) if cand else None
            if not origin:
                continue
            repo = self.repos.setdefault(origin.site, Source(
                origin.site, "repo", True, False, origin.label or origin.origin or origin.site))
            aliases = re.findall(r"[\w-]+\(([^)]*)\)", _modaliases(cand))
            patterns = [a.strip() for group in aliases for a in group.split(",")]
            hits = [m for m in modaliases if any(fnmatch.fnmatchcase(m, x) for x in patterns)]
            if hits:
                self.modalias[pkg.shortname] = hits
            if hits or RE_DRIVERISH.search(pkg.shortname):
                info = self._info(pkg)
                self.packages[pkg.shortname] = info
                repo.drivers.append(info)

    @staticmethod
    def _info(pkg) -> PkgInfo:
        cand = pkg.candidate
        return PkgInfo(pkg.shortname, pkg.installed.version if pkg.installed else "",
                       cand.version if cand else "",
                       cand.origins[0].component if cand and cand.origins else "",
                       _versions(pkg))

    def sources(self) -> list[Source]:
        out = [Source(c, "component", c in self.components,
                      bool(glob.glob(f"/etc/apt/sources.list.d/devmgr-{c}.sources")),
                      COMPONENT_TEXT[c]) for c in COMPONENTS] if self.debian else []
        if self.debian:
            out.append(Source(BACKPORTS, "component", self.backports,
                          bool(glob.glob("/etc/apt/sources.list.d/devmgr-backports.sources")),
                              "Versões mais novas de drivers, Mesa, firmware e kernel"))
        for key, active in (self.vendors.items() if self.debian else ()):
            vendor = vd.VENDORS[key]
            out.append(Source(key, "vendor", active is not None, True,
                              f"Repositório oficial da {vendor.title}"
                              + (f" · versão {active}" if active else "")))
        managed = {}
        for path in glob.glob("/etc/apt/sources.list.d/devmgr-repo-*.sources"):
            name = path.rsplit("devmgr-repo-", 1)[1].removesuffix(".sources")
            try:
                uri = re.search(r"^URIs: (\S+)", open(path).read(), re.M)
            except OSError:
                uri = None
            if uri:
                managed[name] = uri[1]
        rest = dict(self.repos)
        for name, uri in sorted(managed.items()):
            site = re.sub(r"^https://([^/:]+).*", r"\1", uri)
            found = rest.pop(site, None)
            out.append(Source(name, "repo", True, True, uri, found.drivers if found else []))
        hosts = {re.sub(r"^https://([^/]+).*", r"\1", vd.VENDORS[k].uri)
                 for k, active in self.vendors.items() if active is not None}
        return out + [rest[k] for k in sorted(rest) if k not in hosts]


COMPONENT_TEXT = {
    "contrib": "Software livre que depende de itens fora do Debian",
    "non-free": "Drivers proprietários, como nvidia e Broadcom",
    "non-free-firmware": "Firmware de placas de rede, vídeo e processadores",
}


@dataclass
class Plan:
    """O que o APT faria: {pacote: (versão atual ou '', nova)} e o que sai."""
    changes: dict[str, tuple[str, str]] = field(default_factory=dict)
    removed: list[str] = field(default_factory=list)
    error: str = ""

    @property
    def new(self) -> list[str]:
        return sorted(n for n, (old, _new) in self.changes.items() if not old)

    @property
    def changed(self) -> list[str]:
        return sorted(n for n, (old, _new) in self.changes.items() if old)

    def specs(self, first: list[str]) -> list[str]:
        """'pacote=versão' com os principais na frente."""
        names = [n for n in first if n in self.changes]
        names += sorted(set(self.changes) - set(names))
        return [f"{n}={self.changes[n][1]}" for n in names]


def _same_version(version: str) -> list[str]:
    """Pacotes que existem nesta versão exata: as partes de um mesmo driver."""
    import apt
    return sorted({p.name for p in apt.Cache()._cache.packages
                   if any(v.ver_str == version for v in p.version_list)})


def _simulate(action: str, names: list[str], release: str, pins: str) -> Plan:
    args = ["apt-get", "-s", "-o", "Debug::NoLocking=1", "--allow-downgrades"]
    if release:
        args += ["-t", release]
    with tempfile.NamedTemporaryFile("w", prefix="devmgr-pin-") as pin:
        if pins:
            try:
                with open("/etc/apt/preferences") as f:
                    pin.write(f.read().rstrip() + "\n\n")
            except OSError:
                pass
            pin.write(pins)
            pin.flush()
            args += ["-o", f"Dir::Etc::preferences={pin.name}"]
        proc = subprocess.run([*args, action, "--", *names], capture_output=True, text=True,
                              env=SBIN_ENV, timeout=120)
    changes, removed = parse_apt_changes(proc.stdout)
    error = ""
    if proc.returncode:
        lines = [x for x in (proc.stdout + proc.stderr).splitlines()
                 if x.startswith((" ", "E:")) and "Reading" not in x]
        error = "O APT não consegue fazer esta mudança.\n" + "\n".join(lines[-6:])
    elif not changes and not removed:
        error = "Os pacotes já estão como pedido; não há o que fazer."
    elif action == "remove" and changes:
        error = f"A remoção instalaria outros pacotes: {', '.join(sorted(changes))}."
    return Plan(changes, sorted(removed), error)


def rivals(names: list[str], installed: list[str]) -> list[str]:
    """Outros módulos da NVIDIA que precisam sair, no formato 'pacote-' do APT."""
    if not set(names) & set(NVIDIA_KERNELS):
        return []
    return [f"{n}-" for n in NVIDIA_KERNELS if n in installed and n not in names]


def _installed(names: tuple[str, ...]) -> list[str]:
    out = subprocess.run(["dpkg-query", "-W", "-f", "${db:Status-Status} ${Package}\n", *names],
                         capture_output=True, text=True).stdout
    return [line.split()[1] for line in out.splitlines() if line.startswith("installed ")]


def missing_dependencies(error: str) -> list[str]:
    """Pacotes que faltam segundo as linhas 'x : Depends: y' do APT."""
    return list(dict.fromkeys(re.findall(r"^ \S+ : (?:Pre)?Depends: ([a-z0-9][a-z0-9+.-]+)", error, re.M)))


def simulate(action: str, names: list[str], release: str = "", version: str = "") -> Plan:
    """Pergunta ao APT, como usuário comum e sem alterar nada.

    version prende todos os pacotes daquela versão, para que as partes de um mesmo
    driver andem juntas. As dependências só saem de release se for preciso.
    """
    if action == "install":
        names = [*names, *rivals(names, _installed(NVIDIA_KERNELS))]
    pins = ""
    if version:
        pins = (f"Package: {' '.join(_same_version(version))}\n"
                f"Pin: version {version}\nPin-Priority: 1001\n")
    plan = _simulate(action, names, "", pins)
    if release and plan.error and not plan.changes:
        plan = _simulate(action, names, release, pins)
    # Ao trocar entre versões, o APT às vezes descarta uma dependência nova como se
    # sobrasse. Pedi-la pelo nome resolve.
    asked = list(names)
    while action == "install" and plan.error and not plan.changes:
        missing = [n for n in missing_dependencies(plan.error) if n not in asked]
        if not missing or len(asked) > len(names) + 6:
            break
        asked += missing
        retry = _simulate(action, asked, release, pins)
        if not retry.changes and not missing_dependencies(retry.error):
            break
        plan = retry
    # O helper pede a lista exata, sem a fixação. O APT pode então somar um pacote
    # recomendado; a pessoa precisa confirmar a lista que será aplicada.
    for _ in range(3):
        if action != "install" or plan.error:
            break
        final = _simulate(action, [*plan.specs(names), *(n + "-" for n in plan.removed)], "", "")
        if final.error or (final.changes, final.removed) == (plan.changes, plan.removed):
            break
        plan = final
    wrong = [n for n in names if version and n in plan.changes and plan.changes[n][1] != version]
    if wrong and not plan.error:
        plan.error = f"O APT não aceitou a versão {version} de {', '.join(wrong)}."
    return plan
