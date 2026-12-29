"""The model catalog: which models Lectern can download, and the default for each role and tier.

Defaults must be permissively licensed. That rule is enforced when the catalog loads, so a
catalog edit can't quietly make a restricted model the default.

Defaults are GGUF models, run by llama.cpp everywhere. A model can also have an MLX build: the
same model in MLX's format, which `replaces` it on an Apple Silicon Mac when MLX is switched on
and the build is downloaded (runtime/wiring.py). A build is never a default itself.

A model's `roomy_defaults` are the roles it is the default for on a comfortable machine with room
to spare (hardware/tiers.py `roomy`), in place of the comfortable tier's own default. That is how
the large chat model is the default only where it fits easily.

An image model (`format: sd`, the `image` role) is run by stable-diffusion.cpp, not llama.cpp.
It has three pieces, often from three repositories: the diffusion model, the text encoder and
the VAE, so each of those files may name its own `repo` and `revision`.

A translation model (the `translate` role) is a language's own: an admin adds a language and picks
its model on the Languages page (lectern.modules.translate). So it is never a default, whatever its
licence: nothing picks one unasked. One `superseded_by` a newer version stays listed, so that a
language that has it on disk goes on translating with it, but isn't offered any more.

A voice (`format: piper`, the `voice` role) reads the chat's replies aloud
(lectern.modules.voice). It is a language's own too: a Piper voice file and its config, run on the
CPU by piper-tts. A language's voice is the one an admin picked, else the one marked `default` in
its `voice:` block, which must be permissively licensed like any default.

The layout model (`format: onnx`, the `layout` role) finds the tables, pictures and blocks of text
on a scanned page (lectern.modules.ocr.layout). It runs on the CPU, beside the OCR model rather
than in place of anything, and there is one: nobody chooses it, so it has no defaults and must be
permissively licensed.
"""

from __future__ import annotations

import hashlib
from functools import cache
from importlib import resources
from typing import Literal

import yaml
from pydantic import BaseModel, Field, field_validator, model_validator

from lectern.catalog.languages import LANGUAGE_NAMES
from lectern.hardware.tiers import Tier

Role = Literal["main", "ocr", "ocr.hand", "code", "image", "translate", "voice", "layout"]
OCR_ROLES = frozenset({"ocr", "ocr.hand"})
IMAGE_ROLE = "image"
TRANSLATE_ROLE = "translate"
VOICE_ROLE = "voice"
LAYOUT_ROLE = "layout"
PROMPT_FIELDS = ("{target}", "{text}")  # and `{source}` where the model's prompt names it


class ModelFile(BaseModel):
    path: str
    size: int = Field(gt=0)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    # A file from another repository than the entry's (an image model's text encoder or VAE).
    # Both or neither: a repository without its pinned revision would follow its main branch.
    repo: str | None = None
    revision: str | None = Field(default=None, pattern=r"^[0-9a-f]{40}$")

    @field_validator("path")
    @classmethod
    def _stays_in_the_model_folder(cls, path: str) -> str:
        # Downloads are written to <models>/<id>/<path>; nothing may point outside that.
        parts = path.split("/")
        if (
            not path
            or path.startswith("/")
            or "\\" in path
            or any(p in ("", ".", "..") for p in parts)
        ):
            raise ValueError(f"file path must be a plain relative path: {path!r}")
        return path

    @model_validator(mode="after")
    def _repo_and_revision_together(self) -> ModelFile:
        if (self.repo is None) != (self.revision is None):
            raise ValueError(f"{self.path}: a file's own repo needs its own revision, and back")
        return self


class ModelFiles(BaseModel):
    model: list[ModelFile] = Field(min_length=1)  # several parts for split GGUFs
    mmproj: ModelFile | None = None
    text_encoder: ModelFile | None = None  # an image model's
    vae: ModelFile | None = None  # an image model's
    config: ModelFile | None = None  # a voice's `.onnx.json`

    def all(self) -> list[ModelFile]:
        extra = (self.mmproj, self.text_encoder, self.vae, self.config)
        return [*self.model, *(f for f in extra if f is not None)]

    @model_validator(mode="after")
    def _one_place_per_file(self) -> ModelFiles:
        # They all land in the model's one folder: two with the same path would overwrite.
        paths = [f.path for f in self.all()]
        if len(paths) != len(set(paths)):
            raise ValueError(f"two files with the same path: {paths}")
        return self


class OcrSettings(BaseModel):
    """How an OCR model is asked to read a page: its own prompt, and the longest side (px)
    of the page image it gets. Page images are 300 dpi, far more than a vision model's
    context holds, so each model gets a copy scaled to what it can take.

    `spotting` is the prompt that makes the model give each line with its place on the page,
    and `table` the one that reads a table cut out of it: a model with both reads pages with
    their layout (modules/ocr/spotting.py), and `prompt` is what it falls back to."""

    prompt: str = Field(min_length=1)
    max_side: int = Field(ge=448, le=4096)
    spotting: str | None = Field(None, min_length=1)
    table: str | None = Field(None, min_length=1)

    @model_validator(mode="after")
    def _both_or_neither(self) -> OcrSettings:
        if (self.spotting is None) != (self.table is None):
            raise ValueError("`spotting` and `table` go together: a page's tables are read apart")
        return self


class ImageSize(BaseModel):
    """An image model's sizes on one tier: the square side it makes when none is asked for,
    and the most pixels a picture may have there (a larger ask is scaled down to it)."""

    default: int = Field(ge=256, le=2048, multiple_of=16)
    max_pixels: int = Field(ge=256 * 256, le=2048 * 2048)


class ImageSettings(BaseModel):
    """How stable-diffusion.cpp runs an image model: steps, guidance and sampler, and the
    sizes per tier. A tier missing here isn't one the model is meant for.

    `references` is how many pictures it takes to work from (sd-cli's `-r`); 0 for a model
    that only makes pictures from text. `prompt_guide` is how this model wants its prompt
    written: the prompt gate (modules/image/prompt_gate.py) rewrites the chat's prompt by it
    before the card, and falls back to a general guide without one."""

    steps: int = Field(ge=1, le=100)
    cfg: float = Field(ge=0.0, le=30.0)
    sampler: str = Field(pattern=r"^[a-z0-9_+]+$")
    sizes: dict[Tier, ImageSize] = Field(min_length=1)
    references: int = Field(0, ge=0, le=8)
    prompt_guide: str | None = Field(None, min_length=1)

    @model_validator(mode="after")
    def _the_default_fits(self) -> ImageSettings:
        for tier, size in self.sizes.items():
            if size.default * size.default > size.max_pixels:
                raise ValueError(f"{tier.value}: the default size is over max_pixels")
        return self


class TranslateSettings(BaseModel):
    """What a translation model translates, and how it is asked. It translates both ways between
    any two of its `languages`. Each model family was trained on a prompt of its own, so the
    prompt is the model's: `{source}` (where it names it) and `{target}` become the languages'
    English names, `{text}` the text."""

    languages: list[str] = Field(min_length=2)
    prompt: str = Field(min_length=1)
    # A newer version of this model, in the catalog: a language that has this one goes on
    # translating with it, and the Languages page offers the newer one instead.
    superseded_by: str | None = None

    @field_validator("languages")
    @classmethod
    def _known_and_once(cls, languages: list[str]) -> list[str]:
        unknown = [code for code in languages if code not in LANGUAGE_NAMES]
        if unknown:
            raise ValueError(f"languages without a name in catalog/languages.py: {unknown}")
        if len(languages) != len(set(languages)):
            raise ValueError("a language listed twice")
        return languages

    @field_validator("prompt")
    @classmethod
    def _has_its_fields(cls, prompt: str) -> str:
        missing = [field for field in PROMPT_FIELDS if field not in prompt]
        if missing:
            raise ValueError(f"the prompt needs {', '.join(missing)}")
        return prompt

    def covers(self, *codes: str) -> bool:
        return all(code in self.languages for code in codes)


class VoiceSettings(BaseModel):
    """The language a voice speaks, whether it is that language's voice when none is picked,
    and, for a voice with several speakers, which one speaks."""

    language: str
    default: bool = False
    speaker: int | None = Field(default=None, ge=0)

    @field_validator("language")
    @classmethod
    def _known(cls, language: str) -> str:
        if language not in LANGUAGE_NAMES:
            raise ValueError(f"a language without a name in catalog/languages.py: {language!r}")
        return language


class CatalogEntry(BaseModel):
    id: str
    title: str
    quant: str
    roles: list[Role]
    format: Literal["gguf", "mlx", "sd", "piper", "onnx"]
    repo: str
    revision: str = Field(pattern=r"^[0-9a-f]{40}$")
    licence: str
    permissive: bool
    defaults: dict[Role, list[Tier]] = Field(default_factory=dict)
    # Roles it is the default for on a roomy machine, in place of the comfortable tier's.
    roomy_defaults: list[Role] = Field(default_factory=list)
    ctx: dict[Tier, int] = Field(default_factory=dict)
    files: ModelFiles
    ocr: OcrSettings | None = None  # for models with an OCR role
    image: ImageSettings | None = None  # for an image model
    translate: TranslateSettings | None = None  # for a translation model
    voice: VoiceSettings | None = None  # for a voice
    replaces: str | None = None  # an MLX build: the id of the GGUF model it stands in for
    notes: str | None = None

    @property
    def size(self) -> int:
        return sum(f.size for f in self.files.all())

    @property
    def licence_notice(self) -> bool:
        return not self.permissive

    def source(self, file: ModelFile) -> str:
        """Where a file downloads from on Hugging Face: `<repo>/resolve/<revision>/<path>`,
        the file's own repo and revision when it names them, else the entry's."""
        repo, revision = (file.repo, file.revision) if file.repo else (self.repo, self.revision)
        return f"{repo}/resolve/{revision}/{file.path}"

    @property
    def pin(self) -> str:
        """The version a download is recorded at, to notice that the catalog pins a newer one:
        the entry's revision, or, when some files come from other repos, a digest of every
        revision, so that a newer pin of any piece shows as an update."""
        own = [f.revision for f in self.files.all() if f.revision]
        if not own:
            return self.revision
        return hashlib.sha256("|".join([self.revision, *own]).encode()).hexdigest()[:40]

    def suits(self, tier: Tier) -> bool:
        """Listed for that tier: a context for it, or an image size. A voice and the layout
        model run on the CPU, so every tier can have them."""
        return (
            tier in self.ctx
            or (self.image is not None and tier in self.image.sizes)
            or self.voice is not None
            or LAYOUT_ROLE in self.roles
        )

    @model_validator(mode="after")
    def _defaults_are_permissive_and_in_role(self) -> CatalogEntry:
        if (self.defaults or self.roomy_defaults) and not self.permissive:
            raise ValueError(f"{self.id}: a restricted-licence model can't be a default")
        stray = (set(self.defaults) | set(self.roomy_defaults)) - set(self.roles)
        if stray:
            raise ValueError(f"{self.id}: default for roles it doesn't have: {sorted(stray)}")
        reads_pages = bool(OCR_ROLES & set(self.roles))
        if reads_pages and self.ocr is None:
            raise ValueError(f"{self.id}: an OCR model needs an `ocr:` block (prompt, max_side)")
        if self.ocr is not None and not reads_pages:
            raise ValueError(f"{self.id}: only models with an OCR role take an `ocr:` block")
        return self

    @model_validator(mode="after")
    def _an_image_model_has_its_pieces(self) -> CatalogEntry:
        makes_images = IMAGE_ROLE in self.roles
        if makes_images != (self.format == "sd"):
            raise ValueError(f"{self.id}: the image role and `format: sd` go together")
        if not makes_images:
            if self.image is not None or self.files.text_encoder or self.files.vae:
                raise ValueError(f"{self.id}: only an image model has `image:`, an encoder, a VAE")
            return self
        if self.roles != [IMAGE_ROLE]:
            raise ValueError(f"{self.id}: an image model has the image role only")
        if self.image is None:
            raise ValueError(f"{self.id}: an image model needs an `image:` block")
        if self.files.text_encoder is None or self.files.vae is None or self.files.mmproj:
            raise ValueError(f"{self.id}: an image model has a text encoder and a VAE")
        if len(self.files.model) != 1:
            raise ValueError(f"{self.id}: an image model is one diffusion-model file")
        stray = {t for ts in self.defaults.values() for t in ts} - set(self.image.sizes)
        if stray:
            raise ValueError(f"{self.id}: a default for tiers it has no size for")
        return self

    @model_validator(mode="after")
    def _a_translation_model_says_what_it_translates(self) -> CatalogEntry:
        translates = TRANSLATE_ROLE in self.roles
        if not translates:
            if self.translate is not None:
                raise ValueError(f"{self.id}: only a translation model has a `translate:` block")
            return self
        if self.roles != [TRANSLATE_ROLE]:
            raise ValueError(f"{self.id}: a translation model has the translate role only")
        if self.format != "gguf":
            raise ValueError(f"{self.id}: a translation model is a GGUF model")
        if self.translate is None:
            raise ValueError(f"{self.id}: a translation model needs a `translate:` block")
        if self.defaults:
            raise ValueError(f"{self.id}: picked per language, a translation model is no default")
        return self

    @model_validator(mode="after")
    def _a_voice_has_its_pieces(self) -> CatalogEntry:
        speaks = VOICE_ROLE in self.roles
        if speaks != (self.format == "piper") or speaks != (self.voice is not None):
            raise ValueError(f"{self.id}: the voice role, `format: piper` and `voice:` go together")
        if not speaks:
            if self.files.config is not None:
                raise ValueError(f"{self.id}: only a voice has a `config` file")
            return self
        if self.roles != [VOICE_ROLE]:
            raise ValueError(f"{self.id}: a voice has the voice role only")
        if self.defaults:
            raise ValueError(f"{self.id}: a voice is a language's own: `default` in `voice:`")
        if self.voice.default and not self.permissive:
            raise ValueError(f"{self.id}: a restricted-licence model can't be a default")
        if len(self.files.model) != 1 or self.files.config is None or self.files.mmproj:
            raise ValueError(f"{self.id}: a voice is one .onnx file and its .onnx.json config")
        return self

    @model_validator(mode="after")
    def _the_layout_model_is_one_onnx_file(self) -> CatalogEntry:
        finds_layout = LAYOUT_ROLE in self.roles
        if finds_layout != (self.format == "onnx"):
            raise ValueError(f"{self.id}: the layout role and `format: onnx` go together")
        if not finds_layout:
            return self
        if self.roles != [LAYOUT_ROLE] or self.defaults:
            raise ValueError(f"{self.id}: a layout model has the layout role only, and no defaults")
        if not self.permissive:
            raise ValueError(f"{self.id}: a restricted-licence model can't be the layout model")
        if len(self.files.all()) != 1:
            raise ValueError(f"{self.id}: a layout model is one .onnx file")
        return self

    @model_validator(mode="after")
    def _an_mlx_build_stands_in_for_a_model(self) -> CatalogEntry:
        if self.format != "mlx":
            if self.replaces is not None:
                raise ValueError(f"{self.id}: only an MLX build replaces another model")
            return self
        if self.replaces is None:
            raise ValueError(f"{self.id}: an MLX build says which model it `replaces`")
        if self.defaults or self.roomy_defaults:
            raise ValueError(f"{self.id}: an MLX build can't be a default")
        # An MLX model is a folder, and the runtime takes it from the first file's place.
        if self.files.model[0].path != "config.json":
            raise ValueError(f"{self.id}: an MLX build's first file is its config.json")
        return self


class Catalog(BaseModel):
    schema_version: int = Field(alias="schema")
    models: list[CatalogEntry]

    @model_validator(mode="after")
    def _one_default_per_role_and_tier(self) -> Catalog:
        seen: dict[tuple[str, str], str] = {}
        ids: set[str] = set()
        for entry in self.models:
            if entry.id in ids:
                raise ValueError(f"duplicate catalog id {entry.id}")
            ids.add(entry.id)
            for role, tiers in entry.defaults.items():
                for tier in tiers:
                    key = (role, tier.value)
                    if key in seen:
                        raise ValueError(f"two defaults for {key}: {seen[key]} and {entry.id}")
                    seen[key] = entry.id
            for role in entry.roomy_defaults:
                key = (role, "roomy")
                if key in seen:
                    raise ValueError(f"two defaults for {key}: {seen[key]} and {entry.id}")
                if not entry.suits(Tier.COMFORTABLE):
                    raise ValueError(f"{entry.id}: a roomy default needs a comfortable context")
                seen[key] = entry.id
        return self

    @model_validator(mode="after")
    def _one_layout_model(self) -> Catalog:
        ids = [m.id for m in self.models if LAYOUT_ROLE in m.roles]
        if len(ids) > 1:
            raise ValueError(f"two layout models: {', '.join(ids)}")
        return self

    @model_validator(mode="after")
    def _one_default_voice_per_language(self) -> Catalog:
        seen: dict[str, str] = {}
        for entry in self.models:
            if entry.voice is None or not entry.voice.default:
                continue
            language = entry.voice.language
            if language in seen:
                raise ValueError(f"two default voices for {language}: {seen[language]}, {entry.id}")
            seen[language] = entry.id
        return self

    @model_validator(mode="after")
    def _a_newer_version_is_a_translation_model_here(self) -> Catalog:
        for entry in self.models:
            newer_id = entry.translate.superseded_by if entry.translate else None
            if newer_id is None:
                continue
            newer = self.get(newer_id)
            if newer is None or newer.translate is None or newer_id == entry.id:
                raise ValueError(
                    f"{entry.id}: superseded by {newer_id!r}, no other translation model"
                )
            if newer.translate.superseded_by is not None:
                raise ValueError(f"{entry.id}: superseded by {newer_id}, itself superseded")
        return self

    @model_validator(mode="after")
    def _each_mlx_build_replaces_its_own_gguf_model(self) -> Catalog:
        replaced: dict[str, str] = {}
        for build in self.models:
            if build.replaces is None:
                continue
            model = self.get(build.replaces)
            if model is None:
                raise ValueError(
                    f"{build.id}: replaces {build.replaces!r}, which isn't in the catalog"
                )
            if model.format != "gguf":
                raise ValueError(f"{build.id}: what it replaces must be a GGUF model")
            if set(model.roles) != set(build.roles):
                raise ValueError(f"{build.id}: must have the same roles as {model.id}")
            if model.id in replaced:
                raise ValueError(f"two MLX builds of {model.id}: {replaced[model.id]}, {build.id}")
            replaced[model.id] = build.id
        return self

    def get(self, model_id: str) -> CatalogEntry | None:
        return next((m for m in self.models if m.id == model_id), None)

    def mlx_build_of(self, model: CatalogEntry) -> CatalogEntry | None:
        """The MLX build that stands in for this model, when it has one."""
        return next((m for m in self.models if m.replaces == model.id), None)

    def choices_for(self, role: str) -> list[CatalogEntry]:
        """The models a role can be given, in catalog order. An MLX build isn't one: it
        comes with its model."""
        return [m for m in self.models if role in m.roles and m.replaces is None]

    def layout_model(self) -> CatalogEntry | None:
        """The model that finds what is where on a scanned page."""
        return next((m for m in self.models if LAYOUT_ROLE in m.roles), None)

    def voices_for(self, language: str) -> list[CatalogEntry]:
        """The voices that speak a language, in catalog order."""
        return [m for m in self.models if m.voice is not None and m.voice.language == language]

    def default_voice(self, language: str) -> CatalogEntry | None:
        """The language's voice when an admin picked none."""
        return next((m for m in self.voices_for(language) if m.voice.default), None)

    def voice_languages(self) -> list[str]:
        """The languages some voice speaks, in catalog order."""
        return list(dict.fromkeys(m.voice.language for m in self.models if m.voice is not None))

    def defaults_for(self, tier: Tier, roomy: bool = False) -> dict[str, CatalogEntry]:
        """Role → default model for this tier; on a roomy machine (hardware/tiers.py), a
        model's `roomy_defaults` in place of the tier's."""
        defaults = {
            role: entry
            for entry in self.models
            for role, tiers in entry.defaults.items()
            if tier in tiers
        }
        if roomy and tier is Tier.COMFORTABLE:
            defaults |= {role: entry for entry in self.models for role in entry.roomy_defaults}
        return defaults


def parse(text: str) -> Catalog:
    return Catalog.model_validate(yaml.safe_load(text))


@cache
def load() -> Catalog:
    text = resources.files("lectern.catalog").joinpath("models.yaml").read_text(encoding="utf-8")
    return parse(text)
