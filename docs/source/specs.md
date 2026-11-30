# BioImageFlow Library Specifications

These are the accepted current-design requirements from the October 4 specification review (S), including local primary and secondary features.
The review baseline is source `2cd79a24`; acceptance of intent is not a claim that this candidate implements every requirement.
Clauses marked **Accepted target** require test-oracle review (T) and causal implementation review (C) before conformance or a behavior change is accepted.
Within-machine Direct and managed WorkerPool execution, scientific tools and local result export are in scope; distributed implementation and capability certification remain outside this review.
Current graph, worker, cache and result formats have independent version identities; their version numbers are not interchangeable.

## 1. Introduction and Scope

**BioImageFlow** is a Python library for orchestrating bioimage analysis workflows. Users chain discrete processing steps (**Tools**) into a Directed Acyclic Graph (**DAG**) where data flows between tools via DataFrames.

BioImageFlow addresses three challenges in bioimage analysis:

1. **Environment Isolation:** Tools often require conflicting dependencies (e.g., different Python versions, conflicting CUDA libraries). `ProcessingTool` classes declare `EnvironmentSpec` objects and run in isolated Conda environments when workflows use the Wetlands engine.
2. **Data Provenance:** Reusable computation has a complete scientific identity and immutable selected records; non-reusable executions retain their own explicit outcome and provenance without pretending to be cacheable.
3. **Type Safety:** Declared types and image metadata detect incompatible wiring and scoped validation errors; they do not certify actual pixel contents or biological suitability.

### 1.0 Baseline Contract

BioImageFlow targets Python `>=3.10` for the orchestrator and first-party tool packages.
`bioimageflow-core` targets Python `>=3.9` because it is injected into Wetlands worker environments, including external-binary environments whose dependencies require Python 3.9.
First-party packages are versioned independently and declare bounded requirements for the tested current first-party cohort.
The repository root project is workspace-only: it exists to coordinate local package development and documentation, not as a runtime package imported by users.
Its `dev` dependency group therefore installs the workspace members and repository-only test, lint, and documentation tools.
Runtime dependencies belong in the `[project].dependencies` table of each distributable package, where every third-party requirement declares an explicit compatible lower bound.
Package-local documentation is source-only and is not part of the installed runtime API.
Documentation discovery parses complete TOML and uses the valid declared `[project].name`, normalized under PEP 503, as package identity and wrapper slug; checkout directory spelling is not distribution identity.
The Core source package declares the PEP 561 `py.typed` marker with its public typed API; actual wheel/source-distribution inclusion is a separate package-artifact check.
Public package exports are explicit through each package's `__all__`; names not exported there are internal unless documented otherwise.
Import-boundary checks resolve package-relative imports and include imports in guarded module/class bodies.
The canonical Core worker entry also excludes orchestrator, pandas and pydantic imports from deferred bodies; ordinary scientific callbacks may retain their supported function-scoped imports.
Coordinated release publication validates every selected wheel/source-distribution pair before its first upload, then publishes in dependency order.

### 1.1 Wetlands Integration

BioImageFlow relies on **Wetlands**, an external library for Conda environment isolation.

- **Wetlands** is a lightweight manager that creates Conda environments on demand from a dependency specification (e.g., `{"conda": ["cellpose==3.0"]}`).
- **BioImageFlow** is the orchestrator: it decides *what* to run and *in which order*. **Wetlands** is the executor: it spins up isolated environments and runs Python code inside them.
- Wetlands environments are created lazily on first use.
- By default they remain alive for one workflow execution, while an explicit engine ownership policy can retain them for an engine session or delegate their lifetime to an external manager.
- Processing calls and results use the explicit current Core typed-value protocol over the public Wetlands worker transport; picklability alone does not make a value supported.
- Exceptions raised in the worker are automatically re-raised in the main process with their original stack trace.
- BioImageFlow requires Wetlands `>=2.6.1,<3` and uses only its public top-level API.
- BioImageFlow translates its public `EnvironmentSpec` into the immutable Wetlands 2 `EnvironmentSpec`, provisions with `EnvironmentManager.provision(...).wait_for()`, and starts a `WorkerPool` with `ManagedEnvironment.start()`.
- Processing calls use `WorkerPool.submit_import("bioimageflow_core.worker:execute_processing_task", ...)`.
- `max_workers` selects the Wetlands 2 pool size. Node-effective `max_concurrent` bounds the number of row tasks BioImageFlow keeps active for that node.
- GPU device visibility is configured by the managed environment or external runtime; BioImageFlow does not mutate worker environments.

For Wetlands API details, see [Appendix A: Wetlands API](#appendix-a-wetlands-api).

### 1.1.1 Public Distributed-Execution Integration Contract

The managed public API is described by [Remote cluster experience and public API](remote_cluster_experience_spec.md) and its normative [Remote cluster deployment and execution specification](remote_cluster_technical_spec.md).
The current source implements `RemoteCluster` deployment, preparation, validation, planning, submission, attachment, result download, and cleanup for locked uv projects and existing cluster Python installations.
The detailed specifications retain broader implementation requirements; their status sections distinguish supported adapters from unfinished targets, publication status, and site certification.
Hosts can use this managed interface without assembling transport or staging paths; see the [remote cluster guide](how-to/remote_cluster.rst).

The separately supported lower-level attached Parsl and submitted launcher contracts remain in [§4.5.2](#452-parsl-engine-configuration) and [§4.5.3](#453-submitted-parsl-execution).
The following integration values and operations cover those lower-level contracts as well as shared resource, retry, diagnostic, and result semantics:

- `NodeResourceOverrides`, `Node.resource_overrides`, `Node.set_resource_overrides()`, `Node.effective_resources`, and `effective_node_resources()` provide portable per-instance worker requirements for `ProcessingTool` nodes.
- `validate_parsl_config_ref()` requires an explicit trusted-factory allowlist, resolves the `ParslConfigRef` in an isolated child process, validates secrets, `retries=0`, and executor labels, returns sanitized structured diagnostics, and creates neither a DataFlowKernel nor a workflow run.
- `plan_distributed_execution()` compiles the same recursive processing scope and uses the same cache status, worker-requirement, capacity parser, compatibility, and route functions as Parsl startup. Cached and skipped nodes remain visible without requiring a worker route. The operation records the validated task policy and creates no run, DataFlowKernel, provider allocation, scheduler job, Wetlands environment, or worker.
- `validate_remote_execution_profile()` invokes the public one-shot cluster protocol to validate connectivity, the remote factory, secrets, retries, executor labels, PSI/J availability, and cluster paths without creating a workflow run or scheduler job.
- `NodeFailureDiagnostic` is attached to failed `ProgressEvent` callbacks and is persisted as a separate diagnostic progress event for both `WorkflowRun.diagnostics()` and `RemoteWorkflowRun.diagnostics()`.
- `prepare_remote_submission()` copies all explicit root-input and node-override `LocalUpload` values plus uploaded pre-launch bytes into an owned immutable bundle and returns a single-use `PreparedRemoteSubmission`. Submission verifies and consumes that bundle and never rereads the original local paths. Cluster-resident pre-launch files remain typed external sources until the cluster agent snapshots them into the launcher run.
- `get_execution_capabilities()` reports Direct, Wetlands, Parsl modes, PSI/J, planning, validation, diagnostics, resource overrides, remote node path overrides, and immutable-upload support without importing optional Parsl or PSI/J runtimes.
- `WorkflowRun.plan_retry()` and `RemoteWorkflowRun.plan_retry()` produce a strict JSON-safe `RunRetryPlan` for any retained terminal run. Ordinary retries reuse current cache selections; `RecomputeRequest` previews exact scoped selections and optional downstream cascade. The plan binds canonical storage, parent status revision, cache-selection revision, retained submission digest, and retained staged-material digest. `start_retry(plan)` is the idempotent restart-safe public confirmation boundary. Starting rejects active executions, durably journals invalidation of only current pointers, clones the retained invocation, copies run-owned input and bootstrap trees, reuses verified content-addressed uploads without rereading laptop paths, and records the complete plan. Remote mutation uses only the public cluster protocol, and uncertain submission is never automatically repeated.
- `WorkflowRun.export_result(destination)`, `RemoteWorkflowRun.export_result(destination)`, and `WorkflowExecutionContext.export_result()` expose one verified, atomic, idempotent result-bundle contract. Owned assets are rehydrated beneath the destination and declared external paths remain external values. `WorkflowExecutionContext.export_result_bundle()` installs the identical verified bundle without hydrating a return. `WorkflowRun.load_result()` is a separate local-only storage-backed read operation.

Every cross-process report has `to_dict()` and `from_dict()` methods and a versioned schema where applicable.
Scoped node paths are used consistently by planning, progress, and failure diagnostics.
Secrets and live Parsl objects are never serialized.
Resource placement values do not contribute to result or cache keys.

### 1.2 Package Architecture

BioImageFlow is split into two packages:

**`bioimageflow-core`** — The shared foundation. Installed in the main process **and** in every tool worker environment. Contains the type system, tool base classes (`BaseTool` and `ProcessingTool`), argument passing, and I/O dispatch helpers. It declares NumPy because shared-memory helpers expose NumPy array views, and it avoids orchestrator-only dependencies such as pandas, pydantic, and image IO stacks.

**`bioimageflow`** — The orchestrator. Installed only in the main process. Contains the graph engine, execution engines, column resolution, cache management, workflow coordination, and `DataFrameTool` base class. Depends on `bioimageflow-core`, `pandas`, `pydantic`, and the local runtime dependencies. The execution backends are `direct`, `wetlands`, and the optional, lazily imported `parsl` backend.

Common source, merge, conversion, and glue tools live in the first-party `bioimageflow-common-tools` companion package, not in the orchestrator package.

This split ensures that worker environments carry only the minimal footprint needed to run tool logic, while the main process has the full orchestration capabilities.

```text
bioimageflow-core (all environments)       bioimageflow (main process only)
├── types.py        # Type system          ├── dataframe_tool.py # DataFrameTool base class
├── environment.py  # EnvironmentSpec      ├── registry.py       # Tool registry
├── tool.py         # BaseTool,            ├── resolution.py     # Column resolver
│                   #   ProcessingTool,    ├── template.py       # Output templating
│                   #   IOModel, GUIMeta   ├── cache/            # Hashing and publication
├── arguments.py    # Arguments            ├── storage/          # Records and output views
├── io.py           # I/O dispatch (*)     ├── node.py           # Node, ColumnRef
├── shm.py          # Shared memory (*)    ├── engine/           # Scheduling and dispatch
├── worker.py       # Worker entry point   ├── backends.py       # Processing backend seam
└── worker_protocol.py # Envelopes/origins ├── parsl/            # Optional Parsl backend
                                           ├── worker_origins.py # Worker-origin resolution
                                           ├── events.py         # Progress event values
                                           ├── validation/       # Pydantic validation
                                           ├── tool_loader.py    # Versioned package loading
                                           └── workflow/         # Workflow coordination

(*) io.py and shm.py use NumPy at runtime and NumPy is a declared
    `bioimageflow-core` dependency so shared-memory APIs work in every
    worker environment.
```

The framework automatically adds `bioimageflow-core` to the dependencies of every Wetlands environment.
BioImageFlow 0.10.0 requires `bioimageflow-core>=0.6.0,<0.7` in both the orchestrator and processing workers so annotation resolution has the same supported contract across execution boundaries.

The orchestrator package exposes its final public imports explicitly while implementation modules remain focused.
The scheduler owns graph, cache, progress, and failure semantics; execution-specific processing dispatch is isolated behind the `ProcessingBackend` protocol so all backends use those semantics.

Pydantic-based validation of `Inputs`/`Outputs` is performed exclusively in the orchestrator (`bioimageflow` package), which does declare `pydantic` as a dependency. Worker environments never run Pydantic validation.

---

## 2. Type System

*Module: `bioimageflow_core.types`*

BioImageFlow uses a type system based on Python's `Annotated` types. Types carry metadata that enables compatibility checking between upstream outputs and downstream inputs.

### 2.1 Enumerations

```python
class Semantic(str, Enum):
    """What the pixel values represent."""
    BINARY = "binary"             # 0/1 (Masks)
    LABEL = "label"               # Integer IDs (Segmentation)
    INTENSITY = "intensity"       # Raw physical values (CT, MRI)
    PROBABILITY = "probability"   # 0.0-1.0 Floats
    DISPLACEMENT = "displacement" # Vector fields
    FEATURE = "feature"           # Embeddings

SCALAR_IMAGE_SEMANTICS = frozenset({
    Semantic.INTENSITY,
    Semantic.BINARY,
    Semantic.LABEL,
    Semantic.PROBABILITY,
})
"""Semantic values for scalar raster images.

Use this group for tools that consume displayable scalar images without
requiring a specific pixel meaning, such as visualization and montage tools.
It intentionally excludes vector fields and feature images.
"""

class Layout(str, Enum):
    """Axis ordering of the image data."""
    # 2D variants
    PLANAR = "YX"
    PLANAR_CHANNEL = "CYX"
    PLANAR_TIME = "TYX"
    PLANAR_TIME_CHANNEL = "TCYX"

    # 3D variants
    VOLUMETRIC = "ZYX"
    VOLUMETRIC_CHANNEL = "CZYX"
    VOLUMETRIC_TIME = "TZYX"

    # 4D variants
    VOLUMETRIC_TIME_CHANNEL = "TCZYX"

    @property
    def ndim(self) -> int:
        return len(self.value)
```

### 2.2 ImageSpec and SharedArray

```python
@dataclass(frozen=True)
class ImageSpec:
    """
    Defines type constraints (metadata attached to Annotated types).
    Empty sets mean 'any' (wildcard).
    """
    semantics: Set[Semantic] = field(default_factory=set)
    layouts: Set[Layout] = field(default_factory=set)
    dtypes: Set[str] = field(default_factory=set)       # e.g. {"uint8", "float32"}
    formats: Set[str] = field(default_factory=set)       # e.g. {".tif", ".nii.gz"}

@dataclass(frozen=True)
class SharedArray:
    """
    A scoped numeric file-backed reference transported by the typed codec.
    Local owner binding is excluded from wire, equality and hash identity.
    """
    name: str                  # Bounded allocation token inside the admitted scope
    shape: Tuple[int, ...]
    dtype: str
    scope_id: str
    _owner: Any = field(default=None, compare=False, hash=False, repr=False)
```

### 2.3 Image Annotations

```python
def ImageShared(
    semantics=None, layouts=None, dtypes=None, gui=None
) -> Any:
    """Returns Annotated[SharedArray, ImageSpec(...), optional GUIMeta]."""
```

`ImageSpec` captures its four constraint collections as immutable frozensets with stable value equality and hashing; later edits to original collections do not change metadata authority.
Both `Optional[Annotated[Path, ImageSpec(...), GUIMeta(...)]]` and `Annotated[Optional[Path], ImageSpec(...), GUIMeta(...)]` remain supported on the declared Python floors.

File-based image fields are declared directly as
`Annotated[Path, ImageSpec(...)]`. Add `GUIMeta(...)` as another `Annotated`
metadata entry when the field needs GUI hints. `ImageShared(...)` remains a
factory for shared-memory image fields; its constraint parameters accept a
single value, a set, or `None` (wildcard).

**Usage examples:**
```python
from pathlib import Path
from typing import Annotated

from bioimageflow_core import (
    Connectable,
    ImageShared,
    ImageSpec,
    GUIMeta,
    Layout,
    SCALAR_IMAGE_SEMANTICS,
    Semantic,
)

# File-based MRI input
MRI_File = Annotated[
    Path,
    ImageSpec(
        semantics={Semantic.INTENSITY},
        layouts={Layout.VOLUMETRIC},
        formats={".nii.gz"},
    ),
]

# Shared memory video stream
Video_Stream = ImageShared(semantics=Semantic.INTENSITY, layouts=Layout.PLANAR_TIME_CHANNEL, dtypes="uint8")

# Displayable scalar image input for visualization tools
Displayable_Image = Annotated[
    Path,
    ImageSpec(semantics=SCALAR_IMAGE_SEMANTICS),
]

# Image input with GUI metadata
Visible_Input = Annotated[
    Path,
    ImageSpec(semantics={Semantic.INTENSITY}),
    GUIMeta(display_name="Input image", connectable=Connectable.BY_DEFAULT),
]
```

### 2.4 Type Compatibility

Two types are **compatible** when their `ImageSpec` constraints overlap, checked per attribute (semantics, layouts, dtypes, formats) using **asymmetric wildcard** semantics:

| Producer | Consumer | Result |
|----------|----------|--------|
| any      | empty    | Compatible (consumer accepts anything) |
| empty    | non-empty | Compatible with **warning** (unverified) |
| non-empty | non-empty | Compatible only if sets intersect |

```python
def check_compatibility(producer_spec: ImageSpec, consumer_spec: ImageSpec) -> bool:
    """Returns True if the producer's output is acceptable for the consumer's input."""
    for attr in ["semantics", "layouts", "dtypes", "formats"]:
        producer_values = getattr(producer_spec, attr)
        consumer_values = getattr(consumer_spec, attr)
        if not consumer_values:
            continue
        if not producer_values:
            warnings.warn(f"Producer does not declare '{attr}'; cannot verify.")
            continue
        if not producer_values.intersection(consumer_values):
            return False
    return True
```

This check is used during [input binding](#46-input-binding-logic-graph-construction) to validate that a column reference's upstream type is compatible with the consuming input field's type.

`SCALAR_IMAGE_SEMANTICS` is only a convenience set for consumers that accept
several scalar image semantics. It does not change the compatibility relation:
a `BINARY` producer remains incompatible with a strict `INTENSITY` consumer
unless the consumer explicitly declares a set containing `BINARY`.

**Wire-shape serialization:** `bioimageflow.validation.serialize_image_spec(spec) -> dict | None` returns a JSON-friendly representation of an `ImageSpec` — `{"semantics": [...], "layouts": [...], "dtypes": [...], "formats": [...]}` with enum value strings (e.g. `"intensity"`, `"YX"`). This is the canonical shape for callers (GUIs, linters, documentation generators) that need to expose type information over the wire. `get_inputs_schema(tool)` includes it alongside the raw `ImageSpec` object under `image_spec_serialized`.

**Tool-level wire-shape serialization:** For a full per-field wire-format schema, callers should use `bioimageflow.validation.serialize_input_schema(tool_class) -> dict[str, dict]` and `serialize_output_schema(tool_class) -> dict[str, dict]`. Both accept tool classes without instantiation; configured output serialization also accepts the admitted tool instance so its captured declaration facade remains authoritative.
They return fully JSON-serializable projections and `{}` when the respective declaration is absent; unsupported declarations or default projections raise instead of becoming empty schema success.

For per-tool (not per-field) facts, callers use `bioimageflow.validation.serialize_tool_metadata(tool_class) -> dict[str, Any]`. Returned keys: `tool_type` (`"ProcessingTool"` | `"DataFrameTool"`), `accepts_upstream` (bool — `True` for `ProcessingTool`; for `DataFrameTool` reflects the class attribute), `dynamic_outputs` (bool — `True` when the tool overrides `DataFrameTool.resolve_outputs` or `resolve_merge_schema`), `dataframe_output` (bool — `True` when the node exposes its full result DataFrame as a graph-level output), and `row_consumption` (`"mapped"` or `"collective"` for a `ProcessingTool`, `None` for a `DataFrameTool`). GUIs use this to suppress the upstream pin on source DataFrameTools, render full-DataFrame output pins, communicate row semantics, and know whether to call `serialize_resolved_outputs(node)` for per-column output pins.

For *configured-node* output resolution, callers use `bioimageflow.validation.serialize_resolved_outputs(node) -> dict[str, Any]`. Returns `{"resolved": True, "columns": <schema>}` when the node's `get_output_schema()` resolves; otherwise `{"resolved": False, "columns": {}}`. The `columns` payload has the same shape as `serialize_output_schema` — either per-field entries or the `{"_passthrough": True, ...}` marker. GUIs use this to render per-column output pins on configured nodes (e.g. `Generate(column_name="x")` or fully-configured merge tools) and to know when to fall back to a placeholder pin.

For inputs, each field entry has exactly these keys:

```python
{
    "type": "float",                 # display-name string (see rules below)
    "type_spec": {"kind": "float"},   # finite semantic annotation descriptor
    "required": True,                # bool; True iff no class-level default
    "nullable": False,               # bool; True iff the type admits None
    "connectable": "not_by_default", # "never" | "not_by_default" | "by_default"
    "default": 1.0,                  # JSON-safe default, or None
    "display_name": "Blur sigma",    # GUIMeta.display_name or None
    "description": "…",              # GUIMeta.description or None
    "group": "advanced",             # GUIMeta.group or None
    "min": 0.1,                      # GUIMeta.min or None
    "max": 50.0,                     # GUIMeta.max or None
    "step": 0.1,                     # GUIMeta.step or None
    "path_picker": "file",          # "file" | "folder" | "both" | None
    "choices": ["fast", "accurate"], # from Literal[...] / Enum, or None
    "image_spec": {...},             # serialize_image_spec(...) or None
}
```

The `type` display name follows deterministic rules: bare Python types use `__name__` (`"int"`, `"float"`, `"str"`, `"bool"`, `"Path"`); `list` / `dict` / `tuple` generics collapse to `"list"` / `"dict"` / `"tuple"`; `Literal[...]` uses the type of the first literal (the enumeration is carried by `choices`, not `type`); `Enum` subclasses become `"str"`; `Annotated[X, ...]` unwraps to `X`; `Optional[X]` / `X | None` uses the display name of `X` (None-ness is expressed by `nullable`, not by `type`); `Annotated[Path, ImageSpec(...)]` and `ImageShared(...)` emit `"ImageFile"` and `"ImageShared"` respectively.
The finite `type_spec` preserves primitive, Path, scoped-reference/array, union, collection and choice structure without evaluating Python expressions.
Image, GUI and viewer metadata remain explicit and survive either ordering of Optional and Annotated wrappers.
The reserved value `"any"` denotes a column whose runtime type is unknown — emitted by `resolve_outputs` / `resolve_merge_schema` for dynamic columns whose name (but not concrete type) is known at graph-construction time, and by `Concat.resolve_merge_schema` when two upstream schemas declare the same column with conflicting types.

The `connectable` field uses three-state strings: `"never"` (no pin, no toggle), `"not_by_default"` (pin hidden by default, a GUI checkbox reveals it), and `"by_default"` (pin visible by default, a GUI checkbox can hide it). Callers that only care whether a field has a pin should treat both `"not_by_default"` and `"by_default"` as connectable.
DataFrameTool keyword parameters are constant-only, so their serialized input fields always report `connectable="never"`, including when field metadata would otherwise request a pin.
Their complete upstream DataFrames are connected through positional inputs, independently of these parameter fields.

The `path_picker` field is a GUI-only hint for path-typed inputs: `"file"` offers file selection, `"folder"` offers folder selection, and `"both"` offers both actions. `None` leaves the choice to the GUI's type-based inference. It does not validate whether a runtime value exists or is a file or directory.

`required`, `nullable`, and the type-display rules are three orthogonal concerns:

- `required` is determined solely by presence of a class-level default on `Inputs`: a field with no default is `required=True`, even when its type is `Optional[X]` or `X | None`. A caller of a tool whose field is typed `Optional[int]` with no default must pass *something* — but `None` is acceptable when `nullable=True`.
- `nullable` is determined solely by the type annotation: `True` iff the annotation (after unwrapping `Annotated[...]`) is a `Union` whose args include `NoneType`. It is independent of whether a default exists. GUIs should use `nullable` (not `required`) to decide whether to expose a "set to null" affordance.
- The `type` display name strips `None` from unions — `Optional[int]` displays as `"int"` — because the None-ness is carried by `nullable`, not by `type`.

Output fields retain `type`, `type_spec`, `required`, `nullable`, `default`, `image_spec` and optional template/viewer metadata; requiredness and nullability remain independent just as for inputs. `output_role` identifies exact destinations, naming bases and returned references; `file_group` carries the immutable owner kind/keys and its display description for exact destinations. `template` is present for explicit `Template(...)` and `PathBase(...)` declarations. `viewer` is present when an output annotation carries the worker-safe `ViewerSpec` described in §14.3. If an output annotation carries `GUIMeta`, the serialized output entry also includes JSON-safe `GUIMeta` fields (`connectable`, `display_name`, `description`, `group`, `min`, `max`, `step`) so GUIs can label output pins and tooltips. For a `Passthrough` subclass (see §3.5 `DataFrameTool`), schema inspection represents inherited upstream columns and retains any added declared output fields and their type/image/viewer metadata.
Configured node resolution joins inherited Passthrough ports with declared additions before publishing its detached projection.
Static native declarations and configured resolver results have distinct authorities: an override's resolved type and metadata must not be replaced by the same-named raw Outputs annotation.
Known heterogeneous Any and genuinely dynamic schemas remain valid; resolution failure is explicit, and a dynamic upstream does not become an empty known schema.
A DataFrameTool without Outputs and without a configured resolver has dynamic Node schema `None`, independently of the absent-declaration metadata projection `{}`; an explicit resolver returning `{}` instead declares a known-empty schema and refuses named column references.

Callers that want the Python-facing objects (raw `type`, raw `Connectable`) should keep using `get_inputs_schema(tool)` instead; the two APIs are complementary.

### 2.5 Interface Type Constraints

`Inputs` and `Outputs` models must use only standard-library types and `bioimageflow-core` metadata types such as `ImageSpec`, `GUIMeta`, `ViewerSpec`, and `ImageShared`. File-based image fields use `Annotated[Path, ImageSpec(...)]`. Arbitrary third-party classes are not portable interface declarations.
This annotation restriction does not prohibit supported scientific runtime values: the current typed task/result grammar in §5.2 transports numeric NumPy arrays and scalars, paths and scoped array references.
PIL images and arbitrary object instances do not gain transport support from picklability. `Outputs` is required on `ProcessingTool` (defines the serialization contract and output templates). On `DataFrameTool`, `Outputs` is optional — when declared, it enables construction-time validation of downstream column references (see [Section 3.5](#35-dataframetool)).

**Runtime type resolution contract:** File-based image annotations and `ImageShared` are distinct for graph-level compatibility checking (`check_compatibility`), while their common image-dispatch validation contract admits `Union[Path, str, SharedArray]`.
This permissive validation supports `load_image()` without changing the declared graph interface.
The current Pydantic constant-validation builder retains original annotations; an adapter implementing this broader validation contract remains an explicit implementation gap.
Cached `SharedArray` values are persisted as record-owned `.npy` assets and rehydrated as fresh `SharedArray` values before downstream dispatch; the persisted file is not a replacement for the runtime shared-memory interface (see [Section 8.2](#82-lifecycle)).

---

## 3. Tool Definition

BioImageFlow provides two kinds of tools with distinct data-flow contracts:

- **`ProcessingTool`** — provides one row/batch processing contract, called locally by Direct or dispatched to isolated Wetlands or attested Parsl workers according to the selected backend.
- **`DataFrameTool`** — transforms DataFrames in the main process. The single `transform` method has full access to Pandas.

Both inherit from `BaseTool`, which provides shared metadata attributes (`display_name`, `documentation`, `category`, `tags`, `Inputs`) and graph wiring via `__call__`.

### 3.1 EnvironmentSpec

**Accepted target — S03:** Execution captures an independent validated effective recipe and per-environment configuration before callbacks or run-visible effects; later replacement declarations or effective configuration changes affect later captures only.
Read-only/frozen metadata must not expose mutable dependency authority to callers.

*Module: `bioimageflow_core.environment`*

Processing tools declare their environment requirements via an `EnvironmentSpec` object. This object is defined **once** and shared by reference across all tools that use the same environment.

The public constructor is `EnvironmentSpec(name, dependencies, allow_flexible_versions=False)`.
The frozen object captures its validated recipe independently of the caller's dictionary and nested lists or local dependency dictionaries.
Each `dependencies` read returns a fresh ordinary dictionary/list projection; editing either the original input or a returned projection cannot change the admitted recipe.
`snapshot_value(spec)` reconstructs an equal independent `EnvironmentSpec`, preserving its name, captured dependencies and flexibility flag.

**Defining an environment:**
```python
from bioimageflow_core import EnvironmentSpec

cellpose_env = EnvironmentSpec(
    name="cellpose",
    dependencies={"conda": ["cellpose==4.0.8"], "python": "3.12"}
)

stardist_env = EnvironmentSpec(
    name="stardist",
    dependencies={"conda": ["stardist==0.9", "tensorflow>=2,<3"], "python": "3.11"},
    allow_flexible_versions=True,
)
```

`EnvironmentSpec` validates package-index dependencies when it is constructed.
Pip entries use the complete PEP 508 requirement grammar, including extras, markers and direct URLs with or without spaces around `@`; their declared text is preserved.
By default, an index requirement must contain a non-wildcard `==` or `===` constraint; additional valid conjuncts may coexist with that fixed constraint without a satisfiability solve.
Conda entries retain channel prefixes, version and optional build text: `==version`, `=version=build` and `==version=build` are fixed only when their version and build contain no wildcard, while a single `=version` is a fuzzy constraint.
Named channel/subdirectory and URL channel prefixes remain part of the captured declaration; Wetlands translation moves those prefixes into the ordered channel list under the source-pinning qualification below.
Set `allow_flexible_versions=True` only when the environment intentionally accepts resolver flexibility; valid explicit ranges, exclusions and wildcards are then admitted, but bare names and malformed or empty constraints still raise `ValueError`.
The supported Conda string grammar covers channel-qualified names, explicit version constraints and optional builds; it does not accept arbitrary MatchSpec bracket or hash forms.
Direct references such as `"bioimageflow-core @ file:///..."` and Wetlands local dependency dicts are already anchored and do not need a package-index version specifier.

For Wetlands execution, a missing `channels` key starts with channels named by `channel::package` Conda dependencies, in dependency order, followed by `conda-forge` as a fallback. With no prefixes, the channel list is `("conda-forge",)`. Repeated channel names are removed while preserving the first occurrence, which defines channel priority. When `channels` is present, its declared order takes priority; prefix channels not already listed are appended, and `conda-forge` is not added automatically. This permits an intentional explicit channel list without conda-forge. Wetlands requires at least one resulting channel.

Wetlands 2 rejects channel-qualified Conda dependencies, so BioImageFlow passes `atlas>=0` and `("bioimageit", "conda-forge")` for `bioimageit::atlas>=0` with no declared channels. This makes both channels available to solve Python and package dependencies but does not pin `atlas` to `bioimageit`: another configured channel could supply it. True per-package source pinning requires coordinated Wetlands support for channel-qualified requirements or an equivalent source constraint.

Multiple tools can reference the same `EnvironmentSpec`. BioImageFlow validates the workflow graph before execution: reachable tools sharing the same `name` must declare identical `dependencies`, or `EnvironmentMismatchError` is raised with the conflicting tool names and dependency declarations. During Wetlands execution, BioImageFlow translates the augmented environment recipe to the Wetlands 2 immutable specification, calls `EnvironmentManager.provision(...).wait_for()`, and lets Wetlands validate whether a ready same-name managed environment can be reused.

BioImageFlow owns the worker-side `bioimageflow-core` dependency. A tool may declare a compatible version constraint, but the environment recipe uses the orchestrator's authoritative exact published version or configured local checkout. A constraint or direct/local reference that would select a different core produces an `environment_incompatible` workflow validation error and is rejected again at provisioning time if validation was skipped.

The default authoritative dependency is `bioimageflow-core==<installed version>`. `BIOIMAGEFLOW_CORE_SOURCE` selects an explicit local project without requiring it to be installed editably in the orchestrator environment; BioImageFlow resolves the path and validates its `pyproject.toml` project name, version, and `bioimageflow_core` package before constructing a Wetlands editable local dependency. The accepted current configuration uses this explicit project path rather than a historical import-derived source flag; retirement of any remaining alias is a C task. An invalid explicit source is a configuration error and never silently falls back to the published core.

`WetlandsEnvManager.inspect_environment()` reports whether the augmented requested recipe is missing, current, or stale without provisioning it.
`recreate(...)` and the `get_or_create(..., replace_existing=True)` entry point explicitly rebuild one Wetlands-managed processing environment, including the current recipe.
Automatic callers inspect first and grant that authorization only for a stale owned recipe; an explicit lifecycle action may force a rebuild.
Forced recreation uses the public `Operation.wait_for_completion()` API introduced in Wetlands 2.5; its runtime capability guard requires that callable API and Wetlands >=2.5.0,<3 before preparation callbacks or destructive effects.
The current supported library dependency cohort requires installed Wetlands >=2.6.1,<3; the older API-introduction guard does not widen that declared dependency range.
False preserves matching warm-pool reuse.
Before effects, the manager captures the selected name, independent validated recipe/Core dependency and valid positive worker count/finite timeout.
Under its existing wrapper lock it synchronously and strictly closes only the selected cached pool, drains that pool’s exact shared-array grants while leaving controller output disposition independent, retires its pool caches, removes the selected managed target through the same public Wetlands manager, provisions with `replace_existing=False`, starts workers and publishes caches only after success.
A close failure propagates with the selected cleanup owner retained for explicit retry; retained bookkeeping does not certify that a partially closed pool is healthy.
Removal, provisioning or startup failure propagates without publishing a running pool; committed removal is destructive and has no rollback, while unrelated environments remain untouched.
Public Wetlands ownership checks still refuse unmanaged or live-resource targets; separate manager instances/processes have no compound generation-exclusivity guarantee, and an identical recipe created between removal and provisioning may be reused.
`on_removal_event` and `on_provision_event` observe their respective public operations.
Ordinary listener exceptions retain Wetlands isolation; the first listener non-Exception `BaseException` is captured without blocking the event thread and rethrown by the owner after replay or public completion, without promising instantaneous background-callback cancellation.
Owner interruption detaches the exact forwarding listener, requests cancellation and independently observes `wait_for_completion()` even when cancellation is interrupted; this public completion wait does not rethrow stored operation outcomes or infer completion from state/exception identity.
Actual waiter interruptions are retried; the original interruption propagates and the next phase never starts.
An unexpected completion-API failure preserves the original error with that failure as its cause and cannot be reported as completed cleanup.
Public operation completion does not certify final operation-thread return, child-process/PID cleanup success or completion of background managed reclamation.
Preparation callbacks distinguish creation, update, worker startup, and warm-pool reuse; their exceptions occur before destructive force effects, and reentrant lifecycle mutation from those callbacks is unsupported.
Ordinary `get_or_create(..., replace_existing=False)` preserves matching warm-pool reuse, and `stop()` remains an explicitly best-effort selected close.
`shutdown_all()` strictly attempts the captured pools, retires successful pools independently, and reports ordinary close or grant-retirement failures through `EnvironmentShutdownError.failures`, an ordered tuple of environment names and original exceptions.
Failed pool and remaining grant ownership stays retained for retry; engine cleanup preserves any admitted scientific primary error while reporting this secondary shutdown failure.

**Dependency normalization:** For cache and provenance hashing, the framework normalizes the dependency specification to avoid false cache misses:
- Dependency lists and tuples retain their declared order; only genuinely unordered sets are canonically sorted.
- Version strings are normalized to PEP 440 canonical form (e.g., `"3.0"` and `"3.0.0"` are treated as equivalent).
- Whitespace is stripped from dependency strings.

It is possible to directly define the EnvironmentSpec in ProcessingTool.environment if only one tool requires the environment.

#### Pre-Built General Environment

*Module: `bioimageflow_core.environment`*

`bioimageflow-core` provides a pre-defined `GENERAL_ENV` constant — a standard scientific image processing environment that covers the majority of "glue" tools. Tools that only need common packages (numpy, scipy, scikit-image, imageio, tifffile, Pillow, pandas) should use `GENERAL_ENV` instead of declaring ad-hoc environments.

```python
from bioimageflow_core import GENERAL_ENV

GENERAL_ENV = EnvironmentSpec(
    name="bioimageflow-general",
    dependencies={
        "python": "3.12",
        "pip": [
            "numpy==2.5.0",
            "scipy==1.18.0",
            "scikit-image==0.26.0",
            "imageio==2.37.3",
            "tifffile==2026.6.1",
            "Pillow==12.3.0",
            "pandas==3.0.3",
        ]
    }
)
```

**When to use `GENERAL_ENV`:** Tools whose only runtime dependencies are a subset of the packages above, or the Python standard library.
For example, a tool that reads an image with imageio, processes it with numpy, and writes it back should use `GENERAL_ENV`.
So should simple source or utility tools such as HTTP downloads implemented with `urllib`, path normalization, CSV/table glue, and small file operations.
Do not create one-off environments for these tasks.

**When NOT to use `GENERAL_ENV`:** Tools that require specialized libraries (cellpose, stardist, SimpleITK, bioio, opencv, etc.) still declare their own `EnvironmentSpec`. The general env catches the long tail of tools that just need standard scientific Python.

**Wetlands engine behavior:** `GENERAL_ENV` is a regular `EnvironmentSpec` — no sentinel, no magic.
The Wetlands engine provisions it on first use and reuses one cached Wetlands 2 worker pool for all tools referencing it.
The pool size follows the workflow environment configuration.

```python
from pathlib import Path
from typing import Annotated

from bioimageflow_core import ProcessingTool, RowConsumption, GENERAL_ENV, IOModel, Arguments, ImageSpec, Semantic, Template

class ThresholdImage(ProcessingTool):
    row_consumption = RowConsumption.MAPPED
    display_name = "Threshold Image"
    environment = GENERAL_ENV

    class Inputs(IOModel):
        input_image: Annotated[Path, ImageSpec(semantics={Semantic.INTENSITY})]
        threshold: float = 0.0

    class Outputs(IOModel):
        output_image: Annotated[Path, ImageSpec(semantics={Semantic.BINARY})] = Template("{input_image.stem}_binary{ext}")

    def process_row(self, arguments: Arguments) -> "Outputs":
        import imageio.v3 as iio
        ...
```

### 3.2 Category

*Module: `bioimageflow_core.tool`*

`Category` is a `str` enum that classifies tools into high-level functional areas. It is optional — tools that don't fit a predefined category can leave it as `None`. Unlike `tags` (free-form, multiple per tool), `category` assigns exactly one canonical function to a tool, making it suitable for UI grouping and filtering.

```python
class Category(str, Enum):
    """High-level functional category for a tool."""
    CONVERSION = "conversion"
    IMAGE_PROCESSING = "image_processing"
    SEGMENTATION = "segmentation"
    REGISTRATION = "registration"
    SPECTRAL_ANALYSIS = "spectral_analysis"
    TRACKING = "tracking"
    MEASUREMENT = "measurement"
    SPOT_DETECTION = "spot_detection"
    DECONVOLUTION = "deconvolution"
    RESTORATION = "restoration"
    COLOCALIZATION = "colocalization"
    STITCHING = "stitching"
    CLASSIFICATION = "classification"
    UTILITIES = "utilities"
```

| Value                | Description                                      |
|---------------------|--------------------------------------------------|
| `CONVERSION`         | Format conversion (file types, bit depth, etc.)  |
| `IMAGE_PROCESSING`   | General image processing (filtering, transforms) |
| `SEGMENTATION`       | Object / region segmentation                     |
| `REGISTRATION`       | Spatial alignment and registration               |
| `SPECTRAL_ANALYSIS`  | Spectral unmixing, channel analysis              |
| `TRACKING`           | Object tracking across time                      |
| `MEASUREMENT`        | Measurement and quantification                   |
| `SPOT_DETECTION`     | Spot / puncta detection                          |
| `DECONVOLUTION`      | Image deconvolution                              |
| `RESTORATION`        | Restoration and super-resolution                 |
| `COLOCALIZATION`     | Colocalization analysis                          |
| `STITCHING`          | Image stitching / montage assembly               |
| `CLASSIFICATION`     | Image or object classification                   |
| `UTILITIES`          | General-purpose utilities                        |

### 3.3 BaseTool

*Module: `bioimageflow_core.tool`*

`BaseTool` is the abstract base class for all tools. It lives in `bioimageflow-core` and provides the common foundation shared by both `ProcessingTool` and `DataFrameTool`.

```python
class BaseTool(ABC):
    """
    Common base for all tools. Provides identity and Inputs.
    Not instantiated directly — use ProcessingTool or DataFrameTool.
    __call__ is NOT defined here — each subclass defines its own calling
    convention to avoid Liskov Substitution violations (ProcessingTool
    accepts keyword-only args; DataFrameTool accepts positional + keyword).
    """
    name: str                       # Unique identifier for the tool
    documentation: str = ""         # Human-readable description
    category: Category | None = None  # High-level functional category
    tags: list[str] = []            # Searchable tags

    class Inputs(IOModel): ...      # Declared by each concrete tool
```

`__call__` is defined on each subclass (`ProcessingTool`, `DataFrameTool`) rather than on `BaseTool`, because the calling conventions differ: `ProcessingTool` accepts only keyword arguments (column references, node shorthand, or constants); `DataFrameTool` accepts positional arguments (upstream nodes) and keyword arguments (`Inputs` parameters). Both use a lazy import guard so that the method exists in worker environments but raises a clear error if accidentally invoked there (see below).

GUIs exposing a tool's schema over the wire should use `bioimageflow.validation.serialize_input_schema(tool_class)` and `serialize_output_schema(tool_class)` — the canonical, JSON-safe representation (see §2.4).

### 3.4 ProcessingTool

*Module: `bioimageflow_core.tool`*

`ProcessingTool` is the base class for row/batch computation using the selected execution backend.
Direct calls the processing methods locally; Wetlands and Parsl dispatch the same processing contract to workers (see [§4.5](#45-environment-configuration)).
The class has no orchestrator-only transformation hooks.

```python
class ProcessingTool(BaseTool):
    """
    Row/batch processing contract for Direct, Wetlands, and Parsl.
    Processing methods run locally or in workers according to the backend.
    """
    environment: EnvironmentSpec    # Required — defines the Wetlands environment
    row_consumption: RowConsumption # Required — mapped or collective row semantics
    collective_reference_inputs: tuple[str, ...] = ()  # Selected auxiliary records, not observations

    class Outputs(IOModel): ...     # Declared by each concrete tool

    def __call__(self, *, name: str | None = None, **kwargs) -> "Node":
        """Create a graph node. No computation occurs.
        name: optional custom node name (default: auto-generated).
        kwargs: ColumnRef, Node shorthand, or constants.
        Only usable in the orchestrator process.
        """
        try:
            from bioimageflow.node import Node
        except ImportError:
            raise RuntimeError(
                f"{type(self).__name__}.__call__() requires the bioimageflow "
                f"orchestrator package. This method is not available in worker "
                f"environments — use process_row/process_batch instead."
            )
        return Node(tool=self, kwargs=kwargs, name=name)

    def process_row(
        self,
        arguments: Arguments,
        *,
        context: ExecutionContext | None = None,
    ) -> "Outputs | list[Outputs]":
        """
        Process a single row using the selected backend.

        Returns:
            - Single Outputs: 1-to-1 mapping (common case).
            - list[Outputs]: 1-to-N mapping. The engine explodes the DataFrame,
              creating child indices for each output. The tool is responsible for
              generating non-colliding file paths.
        """
        raise NotImplementedError(
            f"{type(self).__name__} must implement process_row or process_batch."
        )

    def process_batch(
        self,
        arguments_list: "list[Arguments]",
        *,
        context: ExecutionContext | None = None,
    ) -> "list[list[Outputs]] | list[Outputs]":
        """
        Process all rows at once using the selected backend.
        Override for batch processing (e.g., GPU inference, training).

        Returns:
            - MAPPED list[list[Outputs]]: one inner list per input row (supports 1-to-N).
            - MAPPED list[Outputs]: shorthand for 1-to-1 batch tools (one output per row).
              Each element represents one correlated input position.
            - COLLECTIVE list[Outputs]: zero, one, or many outputs for one operation
              consuming the entire actual input batch, including an empty batch.
              The runtime associates the whole ordered consumed batch with this
              single output group, without per-input aggregate duplication.

        If not overridden, the engine falls back to per-row processing
        via process_row. The engine detects overrides using:
            type(tool).process_batch is not ProcessingTool.process_batch
        """
        raise NotImplementedError  # Never called — engine checks override first
```

Concrete `ProcessingTool` subclasses must override at least one of `process_row` or `process_batch` and must explicitly declare `row_consumption` with a `RowConsumption` enum value. The framework validates these requirements via `__init_subclass__` and raises `TypeError` at class definition time for missing or invalid declarations. `RowConsumption.MAPPED` means aligned input rows are logically independent; it is valid with `process_row` or with a vectorized `process_batch`. `RowConsumption.COLLECTIVE` means one batch operation may combine aligned rows into a collective result and therefore requires a `process_batch` override. This metadata describes input-row meaning, not concurrency or output cardinality.

Mapped tools are not called when their aligned observations are empty; the result has the declared output columns and no rows.
A collective tool is called exactly once with the complete ordered observation list, including `[]`; overriding `process_batch` alone does not make a mapped tool collective.
`context.batch_arguments` is an `Arguments` namespace containing the admitted constants, omitted defaults and resolved collective output paths independently of observations.
A collective tool may declare `collective_reference_inputs` for genuine selected auxiliary records, such as reference images that must still produce blank label artifacts when no spots or tracks exist.
The runtime supplies these records separately as `context.reference_rows`, an ordered tuple of `ReferenceRow(position, row_index, arguments)` whose `arguments` is a dictionary of resolved fields and output paths.
Reference records participate in selected-provider provenance and scientific identity; they are never fabricated observation rows or members of the consumed-observation count.
Tools such as Mosaic may return no outputs for an empty image collection, while a reducer or blank-artifact renderer may return a meaningful output using batch arguments and actual selected references.

**Progress reporting:** `process_row` may declare an optional keyword parameter `task` to receive a `RemoteTaskHandle` for sub-row progress reporting. When present, Wetlands injects the handle automatically. Tools that don't declare `task` are unaffected.

```python
# Partial method sketch; the environment and IOModel declarations are omitted.
from bioimageflow_core import RowConsumption

class MySegmenter(ProcessingTool):
    row_consumption = RowConsumption.MAPPED
    def process_row(self, arguments: Arguments, *, task=None) -> Outputs:
        tiles = split_tiles(arguments.input_image, n=20)
        for i, tile in enumerate(tiles):
            if task:
                task.update(f"Processing tile {i+1}/{len(tiles)}",
                            current=i, maximum=len(tiles))
            result = self.model.predict(tile)
        return self.Outputs(...)
```

The `task` parameter also provides cooperative cancellation via `task.cancel_requested` (see [Cancellation](#13-cancellation)).

**Execution scratch context:** `process_row` and `process_batch` may declare an optional keyword-only `context: ExecutionContext` parameter. The engine injects it only when the method explicitly declares `context`; existing tools with `process_row(arguments)` or `process_batch(arguments_list)` are unchanged.

`ExecutionContext` is defined in `bioimageflow-core`; remote dispatch encodes its declared directory paths and row index as an explicit context dictionary, and the worker reconstructs the context rather than transporting an arbitrary dataclass:

```python
@dataclass(frozen=True)
class ExecutionContext:
    run_dir: Path       # storage_path/cache/v1/results/<shard>/<result-key>/attempts/<attempt-id>/staging/
    assets_dir: Path    # run_dir/assets/
    work_dir: Path      # shared node-level runtime directory, run_dir/work/
    rows_dir: Path      # shared row scratch parent, run_dir/work/rows/
    row_dir: Path | None = None    # private process_row scratch directory
    batch_dir: Path | None = None  # private process_batch scratch directory
    row_index: str | None = None  # original input row index for process_row
    batch_arguments: Arguments | None = None
    reference_rows: tuple[ReferenceRow, ...] = ()
    output_files: Mapping[str, tuple[PlannedFile, ...]] = field(default_factory=dict)
```

`context.work_dir` is shared by every call for the node and always points to `run_dir/work/`. `context.rows_dir` is the shared row scratch parent, `run_dir/work/rows/`. For `process_row`, `context.row_dir` is the private scratch directory for that row: `run_dir/work/rows/<safe_row_id>/`. For `process_batch`, `context.batch_dir` is the private batch scratch directory: `run_dir/work/batch/`.
A supplied row context must use the row-directory role and carry the exact corresponding `RowInvocation.row_index`; a supplied batch context must use the batch-directory role with no row index.
For row calls or chunks, an absent optional row context is valid only when no exact writable declaration requires its owner projection; present contexts are correlated without coercing or normalizing row indices.
Whole-node batches transport the complete file plan once in the batch context, while observation contexts may be absent or carry scratch-only projections.
The output-files mapping is read-only and detached from the controller's held admission plan.
Exact writable declarations require complete owner/member coverage and matching argument paths before scientific callbacks, rather than accepting an empty or swapped owner list.

Runtime scratch directories are for intermediate and implicit runtime files only. Declared outputs must still be written to paths from `Arguments` and returned through `Outputs`. Tools wrapping external binaries that create files relative to their current directory should pass `cwd=context.row_dir` from `process_row` or `cwd=context.batch_dir` from `process_batch` to `subprocess.run()` or equivalent. Shared generated runtime resources that are reused across rows should be placed under `context.work_dir`, preferably in a tool-named child directory. The engine must not use process-wide `os.chdir()`, because direct execution can run nodes in threads.

**Runtime path contract:** Before dispatch, the orchestrator converts the workflow storage root, every `ExecutionContext` directory, every generated `ProcessingTool` output path, and every path-typed `Arguments` value to an absolute runtime path. Relative user-supplied path constants are interpreted once in the orchestrator process, before the tool is called. DataFrame columns declared as path-typed outputs are also stored as absolute paths. Tool implementations may pass framework-provided path arguments directly to file I/O libraries or subprocesses, even when the subprocess runs with `cwd=context.row_dir` or `cwd=context.batch_dir`; tools must not call `resolve()` merely to compensate for framework-relative paths.

**Direct tool definition:**
```python
from pathlib import Path
from typing import Annotated

from bioimageflow_core import ProcessingTool, RowConsumption, IOModel, ImageSpec, Semantic, Arguments, Category, Template

class MySegmenter(ProcessingTool):
    row_consumption = RowConsumption.MAPPED
    display_name = "My Segmenter"
    documentation = "Segments cells."
    category = Category.SEGMENTATION
    tags = ["segmentation"]
    environment = cellpose_env

    class Inputs(IOModel):
        input_image: Annotated[Path, ImageSpec(semantics={Semantic.INTENSITY})]
        diameter: float = 30.0

    class Outputs(IOModel):
        mask: Annotated[Path, ImageSpec(semantics={Semantic.LABEL})] = Template("{input_image.stem}_mask_{row_index}.png")
        cell_count: int

    def process_row(self, arguments: Arguments) -> Outputs | list[Outputs]:
        import cellpose.models
        ...
```

**Tool families via inheritance:**

Tools of the same family often share the same environment. A base class defines the environment (and optionally shared tags, helpers, etc.), and child classes inherit it:

```python
class CellposeBase(ProcessingTool):
    """Base class for all Cellpose-family tools. Defines the shared environment."""
    environment = cellpose_env
    tags = ["cellpose"]

class CellposeSegmenter(CellposeBase):
    row_consumption = RowConsumption.MAPPED
    display_name = "Cellpose Segmenter"
    documentation = "Segments cells using the Cellpose algorithm."

    class Inputs(IOModel):
        input_image: Annotated[Path, ImageSpec(semantics={Semantic.INTENSITY})]
        diameter: float = 30.0

    class Outputs(IOModel):
        mask: Annotated[Path, ImageSpec(semantics={Semantic.LABEL})] = Template("{input_image.stem}_mask_{row_index}.png")
        cell_count: int

    def process_row(self, arguments: Arguments) -> Outputs | list[Outputs]:
        import cellpose.models
        ...

class CellposeTrain(CellposeBase):
    row_consumption = RowConsumption.MAPPED  # Each input row trains an independent model.
    display_name = "Cellpose Train"
    documentation = "Trains an independent custom Cellpose model per input row."
    tags = ["cellpose", "training"]

    class Inputs(IOModel):
        training_images: Annotated[Path, ImageSpec(semantics={Semantic.INTENSITY})]
        training_masks: Annotated[Path, ImageSpec(semantics={Semantic.LABEL})]
        epochs: int = 100

    class Outputs(IOModel):
        model_path: Path = Template("{node_name}_model_{timestamp}")

    def process_batch(self, arguments_list: list[Arguments]) -> list[Outputs]:
        import cellpose.models
        ...  # Returns list[Outputs] — one independent model per row (auto-wrapped)
```

**Inner class inheritance:** `Inputs` and `Outputs` are inner classes that do **not** automatically inherit from the parent's inner classes. If a tool family shares common input fields, the child must explicitly inherit: `class Inputs(CellposeBase.Inputs)`. `IOModel._get_all_annotations()` walks the MRO, so inherited fields are resolved correctly.

**A tool not related to cellpose can still share the environment directly:**
```python
# Partial declaration; add IOModel declarations and a processing method.
class SomeOtherTool(ProcessingTool):
    row_consumption = RowConsumption.MAPPED
    display_name = "Other Tool"
    environment = cellpose_env  # Reuses the cellpose environment without inheriting
    ...
```

**ProcessingTool class attributes:**

| Attribute       | Type               | Description                                        |
|----------------|--------------------|----------------------------------------------------|
| `display_name`  | `str`              | Human-readable tool label; falls back to class name when empty |
| `documentation` | `str`              | Human-readable description                         |
| `category`      | `Category \| None` | High-level functional category (optional)          |
| `tags`          | `list[str]`        | Searchable tags                                    |
| `environment`   | `EnvironmentSpec`  | Wetlands environment specification (shared object) |
| `row_consumption` | `RowConsumption` | Required explicit `MAPPED` or `COLLECTIVE` declaration on every concrete processing class. |
| `collective_reference_inputs` | `tuple[str, ...]` | Selected auxiliary input fields supplied separately from actual collective observations, including empty batches. |
| `resources`     | `ResourceSpec`     | Optional resource requirements (GPU, memory, concurrency). See [Section 10](#10-resource-constraints). |

**Worker state warning:** With Wetlands or Parsl dispatch, worker-side tool reconstruction does not carry state set on `self` during orchestrator graph construction.
Direct calls the local instance and therefore does not certify worker isolation or serialization.
For expensive resources like GPU models, use lazy initialization inside the processing method:

```python
# Partial method sketch; the environment and IOModel declarations are omitted.
class MyTool(ProcessingTool):
    row_consumption = RowConsumption.MAPPED
    _model = None
    _model_key = None

    def process_row(self, arguments):
        key = arguments.model_name
        if self._model is None or self._model_key != key:
            self.clear_model_cache()
            self._model = load_model(key)  # Lazy init in worker
            self._model_key = key
        result = self._model.predict(...)

    def clear_model_cache(self):
        self._model = None
        self._model_key = None
```

Model caches should be bounded and keyed by every argument that changes model construction.
Inference-only arguments should not invalidate weights.

### 3.5 DataFrameTool

**Accepted target — S05:** Concrete DataFrame tools have kind-specific admission, not ProcessingTool worker requirements.
Genuinely dynamic tools without `Outputs` remain supported; discovery reports unresolved schemas honestly and execution validates the actual result at its declared boundary.

*Module: `bioimageflow.dataframe_tool`*

`DataFrameTool` is the base class for tools that transform DataFrames in the main process (no isolated environment). It provides two methods: `merge_dataframes` for combining upstream DataFrames, and `transform` for operating on the merged result. It lives in the `bioimageflow` package.

DataFrameTool calls use **positional arguments** for upstream nodes (whose output DataFrames are passed to `merge_dataframes`) and **keyword arguments** for `Inputs` parameters (constants).
Each positional occurrence supplies its actual selected table's row values, index labels and cardinality in argument order, including repeated upstream arguments.
The chosen `merge_dataframes` method defines their combination: the default inner join matches literal index labels, `CrossJoin` forms the product of the supplied rows, and `Concat` stacks those rows in positional order.
Column references and node shorthand are rejected as DataFrameTool keyword values during construction and recursive workflow validation; no implicit column-to-DataFrame conversion is performed.
Published field inputs may provide constant parameter values, but binding such an input to an upstream column must be rejected when it ultimately targets a DataFrameTool parameter.

GUIs exposing a tool's schema over the wire should use `bioimageflow.validation.serialize_input_schema(tool_class)` and `serialize_output_schema(tool_class)` — the canonical, JSON-safe representation (see §2.4). Tools that declare `class Outputs(Passthrough): pass` are serialized as the marker `{"_passthrough": True}`, signalling to the UI that the tool inherits upstream columns.

```python
from bioimageflow import DataFrameTool

class DataFrameTool(BaseTool):
    """
    Tool that transforms DataFrames. Two-phase lifecycle: merge upstream DataFrames, then transform.
    Optional Outputs for construction-time validation.
    """

    # Optional: declare Outputs(IOModel) for construction-time column validation.
    # If omitted, column validation is deferred to execution time.
    # Use class Outputs(Passthrough): pass if the tool preserves all input columns.

    def __call__(self, *upstream_nodes, name: str | None = None, **kwargs) -> "Node":
        """Create a graph node. No computation occurs.
        positional: upstream Nodes (passed to merge_dataframes).
        name: optional custom node name (default: auto-generated).
        kwargs: Inputs constants.

        Positional argument ordering follows left-to-right convention
        (matching Pandas/SQL): the first argument is the 'left' table,
        subsequent arguments are joined to it sequentially.
        """
        try:
            from bioimageflow.node import Node
        except ImportError:
            raise RuntimeError(
                f"{type(self).__name__}.__call__() requires the bioimageflow "
                f"orchestrator package."
            )
        return Node(tool=self, args=upstream_nodes, kwargs=kwargs, name=name)

    def merge_dataframes(self, dfs: "list[DataFrame]", arguments: "Arguments") -> "DataFrame":
        """
        Combine upstream DataFrames into one.
        Default: inner join on index.

        Args:
            dfs: Output DataFrames from upstream nodes (one per positional arg).
            arguments: Resolved Inputs values (constants).

        Returns:
            A single merged DataFrame.
        """
        # Default: inner join on index (same as InnerJoin — see built-in merge tools below)

    def transform(self, df: "DataFrame", arguments: "Arguments") -> "DataFrame":
        """
        Transform the merged DataFrame.

        Args:
            df: The merged upstream DataFrame (from merge_dataframes).
            arguments: Resolved Inputs values (constants).

        Returns:
            A new or modified DataFrame. May have different rows, columns,
            or index than the input.
        """
        return df  # Default: identity (passthrough)
```

#### Optional `Outputs` for Construction-Time Validation

`DataFrameTool` has a dynamic output schema — whatever `transform()` returns. This means column validation for downstream ColumnRefs is deferred to execution time by default. To enable construction-time validation, tools can optionally declare `Outputs` — the same `IOModel` mechanism used by `ProcessingTool`:

```python
class FilterRows(DataFrameTool):
    display_name = "Filter Rows"

    class Outputs(Passthrough): pass  # Output schema = input schema (all columns preserved)

class CountLabelOverlaps(DataFrameTool):
    display_name = "Count Label Overlaps"

    class Outputs(IOModel):
        image1: str
        label1: int
        label2_count: int
```

Three modes:
- **No `Outputs`** (default): Column validation is deferred to execution time. Use when the output schema is dynamic (e.g., `ColumnRegex`, where columns depend on the regex).
- **`class Outputs(Passthrough)`**: The tool preserves all input columns. `Passthrough` is a special base class provided by `bioimageflow` (alongside `IOModel`). The engine uses the upstream schema for validation. New fields can be declared on `Passthrough` subclasses to indicate columns added by the tool: `class Outputs(Passthrough): cell_count: int`. The engine merges these with the upstream schema for construction-time validation.
- **`class Outputs(IOModel)`**: Explicit output schema. The engine validates downstream ColumnRefs against this declaration at construction time. Supports full `IOModel` annotations including `Annotated[Path, ImageSpec(...)]` and `ImageShared` type metadata for downstream type compatibility checks.

The execution lifecycle for DataFrameTool is:
1. Collect upstream DataFrames (from positional arguments)
2. Resolve `Inputs` parameters into a single `Arguments` object (all constants)
3. Call `merge_dataframes(dfs, arguments)` → merged DataFrame
4. Call `transform(df, arguments)` → final output DataFrame

A merge-only tool overrides `merge_dataframes` and keeps the default `transform` (identity). A transform-only tool overrides `transform` and keeps the default `merge_dataframes` (inner join). A tool that does both overrides both methods.

**DataFrameTool class attributes:**

| Attribute       | Type                                    | Description                                    |
|----------------|-----------------------------------------|------------------------------------------------|
| `display_name`  | `str`                                   | Human-readable tool label; falls back to class name when empty |
| `documentation` | `str`                                   | Human-readable description                     |
| `category`      | `Category \| None`                      | High-level functional category (optional)      |
| `tags`          | `list[str]`                             | Searchable tags                                |
| `accepts_upstream` | `bool` (default `True`)              | Whether the tool accepts positional upstream `Node`s. Set to `False` on source tools (`Files`, `Generate`). |
| `Outputs`       | `IOModel subclass \| Passthrough subclass \| —` | Optional output schema for construction-time validation (see above) |

Source DataFrameTools (`accepts_upstream = False`) do not accept positional arguments. Construction with positional arguments raises `SourceToolUpstreamError`. `Files` and `Generate` are the canonical source tools.

**Dynamic output schema.** Tools whose output column names depend on their inputs (e.g. `Generate`, where `column_name` is a runtime parameter) override the `resolve_outputs(cls, inputs)` classmethod:

```python
class Generate(DataFrameTool):
    accepts_upstream = False

    class Inputs(IOModel):
        column_name: str
        values: list[Any]

    @classmethod
    def resolve_outputs(cls, inputs=None):
        name = (inputs or {}).get("column_name")
        if not name:
            return None
        return {name: {"type": "any", "default": None, "image_spec": None}}
```

`resolve_outputs` returns a dict whose values match the per-field shape produced by `serialize_output_schema` (`{"type": str, "default": Any | None, "image_spec": dict | None}`), or `None` when the schema is unresolvable from the supplied inputs. The default implementation delegates to `serialize_output_schema(cls)` for tools that declare a static `Outputs` class. Implementations must be pure (no I/O, no side effects).

Common-tools merge tools (`InnerJoin`, `CrossJoin`, `JoinOnColumn`, `Concat`, `Collect`) instead override `resolve_merge_schema(cls, upstream_schemas, inputs)` because their output columns depend on the *upstream* schemas, not just on their own inputs. The `Node.get_output_schema()` algorithm (next paragraph) prefers `resolve_merge_schema` over `resolve_outputs` when a merge tool overrides it.

**`Node.get_output_schema()`.** Public method on `Node` that resolves the node's output schema as currently configured. Algorithm:

1. If the tool overrides `resolve_merge_schema` (i.e. is a built-in merge tool), collect upstream schemas via each positional arg's `get_output_schema()` and call `tool.resolve_merge_schema(upstream_schemas, kwargs)`. Return whatever it returns.
2. Otherwise, on a `DataFrameTool`, call `tool.resolve_outputs(kwargs)`.
3. On a `ProcessingTool`, return `serialize_output_schema(type(tool))`.
4. Returns `None` when the schema is unresolvable (any required upstream returns `None`).

`get_output_schema` is idempotent and side-effect free; safe to call repeatedly. Construction-time `ColumnRef` validation (`node["col"]`) consults `get_output_schema` so that dynamic-but-resolvable schemas (e.g. `Generate(column_name="x")["x"]`, or a fully-configured `CrossJoin`) validate without runtime deferral.

**DataFrameTool examples:**

```python
from bioimageflow import DataFrameTool, Passthrough
from bioimageflow_core import IOModel, Arguments

class ColumnRegex(DataFrameTool):
    """Create dynamically named columns from a regex pattern."""
    display_name = "Column Regex"
    tags = ["dataframe", "regex"]

    class Inputs(IOModel):
        column_name: str
        regex: str = r'(?P<column1>\w+)_(?P<column2>\w+)'

    def transform(self, df, arguments):
        import re
        df = df.copy()
        for index, row in df.iterrows():
            m = re.search(arguments.regex, str(row[arguments.column_name]))
            if m:
                for key, value in m.groupdict().items():
                    df.at[index, key] = value
        return df


class FilterRows(DataFrameTool):
    """Filter DataFrame rows by column value constraints."""
    display_name = "Filter Rows"
    tags = ["dataframe", "filter"]

    class Outputs(Passthrough): pass  # All input columns are preserved

    class Inputs(IOModel):
        column_name: str
        min: float | None = None
        max: float | None = None
        numbers_to_remove: str | None = None

    def transform(self, df, arguments):
        if arguments.min is not None:
            df = df[df[arguments.column_name] >= arguments.min]
        if arguments.max is not None:
            df = df[df[arguments.column_name] <= arguments.max]
        if arguments.numbers_to_remove is not None:
            numbers = [float(n) for n in arguments.numbers_to_remove.split(",")]
            df = df[~df[arguments.column_name].isin(numbers)]
        return df


class CountLabelOverlaps(DataFrameTool):
    """Count the number (or average number) of overlapping labels."""
    display_name = "Count Label Overlaps"
    tags = ["aggregation"]

    class Inputs(IOModel):
        label1_min: float | None = None
        label1_max: float | None = None
        average: bool = False

    class Outputs(IOModel):
        image1: str
        label1: int
        label2_count: int

    def transform(self, df, arguments):
        if arguments.label1_min is not None:
            df = df[df['label1'] >= arguments.label1_min]
        if arguments.label1_max is not None:
            df = df[df['label1'] <= arguments.label1_max]
        if not {'label1', 'image1', 'label2'}.issubset(df.columns):
            import pandas as pd
            return pd.DataFrame()
        result = df.groupby(['image1', 'label1'])['label2'].agg(
            lambda x: (x != 0).sum()
        ).reset_index(name="label2_count")
        if arguments.average:
            return result.groupby('image1')['label2_count'].mean().reset_index(
                name='average_number_of_label2_per_label1'
            )
        return result
```

**Built-in merge DataFrameTools:**

BioImageFlow provides DataFrameTools for common merge operations through the `bioimageflow_common_tools` companion package. These override `merge_dataframes` and use the default `transform` (identity):

```python
class InnerJoin(DataFrameTool):
    """Inner join upstream DataFrames on index (default merge behavior)."""
    display_name = "Inner Join"

    class Inputs(IOModel):
        pass

    def merge_dataframes(self, dfs, arguments):
        if not dfs:
            import pandas as pd
            return pd.DataFrame()
        if len(dfs) == 1:
            return dfs[0].copy()
        result = dfs[0]
        for df in dfs[1:]:
            result = result.join(df, how="inner", rsuffix="__bif_dup")
            result = result[[c for c in result.columns if not c.endswith("__bif_dup")]]
        return result


class CrossJoin(DataFrameTool):
    """Cross join for combinatorial expansion."""
    display_name = "Cross Join"
    class Inputs(IOModel):
        suffixes: tuple = ("_left", "_right")


class JoinOnColumn(DataFrameTool):
    """Join upstream DataFrames on a named column (not index)."""
    display_name = "Join On Column"
    class Inputs(IOModel):
        join_column: str
        how: str = "inner"
        suffixes: tuple = ("_left", "_right")


class Concat(DataFrameTool):
    """Concatenate DataFrames vertically."""
    display_name = "Concat"
    class Inputs(IOModel):
        pass


class Collect(DataFrameTool):
    """Gather columns from multiple ancestor nodes into one DataFrame.
    Convenience alias for InnerJoin — makes intent explicit when combining
    scattered columns from different pipeline branches."""
    display_name = "Collect"
    class Outputs(Passthrough): pass
    class Inputs(IOModel):
        pass
    # Uses default merge_dataframes (inner join on index) and default transform (identity)
```

`Collect` is useful when downstream code needs columns from many ancestors without manual ColumnRef wiring for each one:

```python
# Gather columns from multiple ancestors into one DataFrame
all_data = Collect()(raw, masks, stats)
export = save(
    image=all_data["path"],
    mask=all_data["mask"],
    mean_intensity=all_data["mean_intensity"]
)
```

### 3.5a IOModel and Inputs/Outputs

*Module: `bioimageflow_core.tool`*

`Inputs` and `Outputs` are declared as inner classes extending `IOModel`, a lightweight pure-Python base class provided by `bioimageflow-core`. `IOModel` supports annotated fields/defaults and keyword construction with structural field admission (including unknown/missing fields).
It does not perform the orchestrator's declaration/editor or resolved scientific value validation; those are separate phases described below.
Omitted defaults are detached per IOModel instance, while explicitly supplied values retain caller identity.
`IOModel.capture_defaults()` returns owned declared defaults, preserving missing fields versus explicit None; bound SharedArray references retain their exact local owner rather than copying runtime locks or leases.

```python
class IOModel:
    """
    Lightweight declarative base for tool Inputs/Outputs.
    No pandas or pydantic dependency; uses only standard-library features.
    """
    @classmethod
    def _get_all_annotations(cls):
        """Resolve each declaration using available module and class namespaces."""
        import sys
        from types import SimpleNamespace
        from typing import get_type_hints

        annotations = {}
        for klass in reversed(cls.__mro__):
            declared = vars(klass).get("__annotations__", {})
            if not declared:
                continue
            module = sys.modules.get(klass.__module__)
            annotations.update(get_type_hints(
                SimpleNamespace(__annotations__=declared),
                globalns=vars(module) if module is not None else {},
                localns=dict(vars(klass)),
                include_extras=True,
            ))
        return annotations

    def __init__(self, **kwargs):
        unknown = set(kwargs) - set(self._get_all_annotations())
        if unknown:
            raise TypeError(f"Unknown fields: {unknown}")
        for name in self._get_all_annotations():
            if name in kwargs:
                setattr(self, name, kwargs[name])
            elif hasattr(self.__class__, name):
                from bioimageflow_core.defaults import snapshot_value
                setattr(self, name, snapshot_value(getattr(self.__class__, name)))
            else:
                raise TypeError(f"Missing required field: '{name}'")

    def __repr__(self):
        fields = {k: getattr(self, k) for k in self._get_all_annotations()}
        return f"{self.__class__.__name__}({fields})"
```

- **`Inputs`**: Declared on both `ProcessingTool` and `DataFrameTool`. Fields typed as `Annotated[Path, ImageSpec(...)]` or `ImageShared` represent data dependencies; scalar fields represent parameters. Default values are supported.
- **`Outputs`**: Required on `ProcessingTool`, optional on `DataFrameTool`. On `ProcessingTool`, path fields with `Template(...)` defaults are **output templates** resolved by the engine before execution (see [Section 7.1](#71-output-templating-engine)); fields without `Template(...)` defaults (e.g., `cell_count: int`) are computed values returned by the tool. Bare Path outputs are returned references; `PathBase(...)` explicitly declares a naming base for generated file families, and `Template(...)` declares an exact writable destination.
An output-template override may replace a declared pattern but cannot make a bare returned reference writable. On `DataFrameTool`, `Outputs` enables construction-time validation of downstream column references. `DataFrameTool` may also declare `class Outputs(Passthrough): pass` to indicate that all input columns are preserved.

Both models use only standard-library types and `bioimageflow-core` types.
**Accepted target — S04:** IOModel construction performs structural field admission; editor/declaration validation and resolved runtime scientific validation remain distinct phases.
Requiredness, explicit None, class defaults and MISSING are independent; fan-out fallback must satisfy every required target, not merely one target with a default.
Graph constants use a finite faithful reversible grammar or explicit refusal; live arrays/owners and arbitrary objects are not silently stringified into portable definitions.
Supported Python3.9 annotation resolution includes postponed and inherited declarations and retained Annotated metadata; parsing source syntax alone is not capability proof.

**Orchestrator-side validation:** The orchestrator derives validation models from the admitted IOModel declaration.
Editor/declaration diagnostics check current bindings/constants without execution; execution validates resolved values at the dispatch/output boundary.
These phases share declaration meaning without treating editor success as scientific data certification.

`IOModel` annotation introspection resolves postponed annotations in their defining module and class namespaces, including inherited fields, and preserves `Annotated` metadata.
Validation, GUI schema serialization, and execution use that same resolved declaration; unresolved names produce an actionable declaration error rather than silently degrading the field schema.
For deserialized or dynamically created classes whose defining module is not registered, resolution uses the available class namespace and builtins; already resolved annotations, including inherited `Annotated` metadata, remain usable without importing that module.
References that require an unavailable module global raise a declaration error; introspection does not import modules or retain unresolved strings.
The annotation resolver uses the standard library and does not add a Pydantic dependency to `bioimageflow-core`.

```python
# bioimageflow/validation.py (orchestrator-only, has pydantic)
from pydantic import create_model

def build_pydantic_model(tool_model_cls):
    """Convert a IOModel declaration into a Pydantic model for validation."""
    fields = {}
    for name, annotation in tool_model_cls._get_all_annotations().items():
        default = getattr(tool_model_cls, name, ...)  # ... = required
        fields[name] = (annotation, default)
    return create_model(tool_model_cls.__name__, **fields)
```

#### GUIMeta — Field-Level Metadata for GUI Frontends

*Module: `bioimageflow_core.tool`*

`Inputs` and `Outputs` fields can carry optional `GUIMeta` annotations that provide hints to GUI frontends (e.g., node editors, property panels). `GUIMeta` is a frozen dataclass attached via `typing.Annotated`, following the same pattern as `ImageSpec`. For file-based image fields, use `Annotated[Path, ImageSpec(...), GUIMeta(...)]`. For shared-memory image fields, use `ImageShared(..., gui=GUIMeta(...))`.

```python
class Connectable(Enum):
    """Whether a tool input field can be bound to an upstream dataframe column."""
    NEVER = "never"            # No input pin, no toggle — impossible to connect
    NOT_BY_DEFAULT = "not_by_default"  # Pin hidden by default; checkbox reveals it
    BY_DEFAULT = "by_default"  # Pin visible by default; checkbox can hide it

class PathPicker(Enum):
    """Which filesystem values a GUI path picker should offer."""
    FILE = "file"
    FOLDER = "folder"
    BOTH = "both"

@dataclass(frozen=True)
class GUIMeta:
    """
    GUI hints for an Inputs or Outputs field.
    Attached via Annotated — invisible to runtime logic, read by frontends.
    """
    display_name: str | None = None   # Human-readable label shown next to the field
    description: str | None = None    # Longer help text / tooltip
    connectable: Connectable = Connectable.NOT_BY_DEFAULT  # Pin visibility / connectability (Inputs only)
    min: float | int | None = None   # Minimum value (numeric fields)
    max: float | int | None = None   # Maximum value (numeric fields)
    step: float | int | None = None  # Step increment (numeric fields)
    group: str | None = None   # Logical group for tab/section display (e.g. "general", "advanced", "gpu")
    path_picker: PathPicker | None = None  # Path input picker mode; GUI-only
```

**Display text and description:**
- `display_name` — the short, human-readable label a GUI shows next to the widget (e.g. `"Cell diameter"` instead of the raw field name `diameter`). If `None`, frontends should fall back to the field name, typically prettified (snake-case → Title Case).
- `description` — a longer explanation intended for tooltips or inline help panels. Use it to describe *what* the field means, *why* a user would change it, and any units or valid ranges that are not obvious from `min` / `max` / `step`.

Both fields are purely cosmetic hints — the runtime never reads them.

**Connectable states (Inputs only):**
- `Connectable.NEVER` — the GUI offers no column pin or connectability toggle.
  Use for source configuration fields (e.g. file path, glob pattern) or structural settings that the GUI should present as constants.
- `Connectable.NOT_BY_DEFAULT` — the field is connectable, but the pin is hidden until the user enables it via a checkbox. Use for algorithm parameters (thresholds, model names) that are rarely column-bound but occasionally need to be.
- `Connectable.BY_DEFAULT` — the pin is visible out of the box. Use for data inputs (image paths, required columns) that almost always come from a dataframe column.

For `Outputs` fields, `connectable` is ignored (outputs always expose a pin).
These states are GUI hints and do not independently reject Python bindings.
The semantic rule that DataFrameTool parameters accept only constants applies regardless of GUI metadata (see [§3.5](#35-dataframetool)).

**Path picker modes (path Inputs only):**
- `PathPicker.FILE` — offer file selection only.
- `PathPicker.FOLDER` — offer folder selection only.
- `PathPicker.BOTH` — offer both file and folder selection.

`path_picker=None` leaves selection to the GUI's type-based inference. The hint affects rendering only; it does not add filesystem validation and is ignored for non-path fields and Outputs.

**Defaults:** Fields without a `GUIMeta` annotation default to `connectable: Connectable.NOT_BY_DEFAULT` with no numeric constraints, no group, no path-picker override, and no display text or description. A GUI frontend inspects the `Annotated` metadata for each field; if no `GUIMeta` is found, it assumes the field is connectable but with the pin hidden by default, uses the field name as a fallback label, and provides no tooltip. Data input fields (image paths) should use explicit `GUIMeta(connectable=Connectable.BY_DEFAULT)` to make their pins visible.

**Usage:**

```python
from pathlib import Path
from typing import Annotated

from bioimageflow_core import ProcessingTool, RowConsumption, IOModel, ImageSpec, Semantic, Arguments, GUIMeta, Connectable, Template

class CellposeSegmenter(ProcessingTool):
    row_consumption = RowConsumption.MAPPED
    display_name = "Cellpose Segmenter"
    environment = cellpose_env

    class Inputs(IOModel):
        input_image: Annotated[
            Path,
            ImageSpec(semantics={Semantic.INTENSITY}),
            GUIMeta(
                display_name="Input image",
                description="Fluorescence or brightfield image to segment.",
                connectable=Connectable.BY_DEFAULT,
            ),
        ]
        diameter: Annotated[float, GUIMeta(
            display_name="Cell diameter",
            description="Approximate diameter of cells in pixels. Set to 0 for auto-detection.",
            min=0.0, max=500.0, step=0.5, group="general",
        )] = 30.0
        model_type: Annotated[str, GUIMeta(
            display_name="Model",
            description="Cellpose pretrained model — e.g. 'cyto3', 'nuclei'.",
            group="general",
        )] = "cyto3"
        flow_threshold: Annotated[float, GUIMeta(
            display_name="Flow threshold",
            description="Maximum allowed flow error. Lower values reject more masks.",
            min=0.0, max=1.0, step=0.05, group="advanced",
        )] = 0.4
        use_gpu: Annotated[bool, GUIMeta(
            display_name="Use GPU",
            description="Run inference on GPU when available.",
            connectable=Connectable.NEVER, group="gpu",
        )] = True

    class Outputs(IOModel):
        mask: Annotated[
            Path,
            ImageSpec(semantics={Semantic.LABEL}),
            GUIMeta(
                display_name="Segmentation mask",
                description="Label image where each cell has a unique integer ID.",
            ),
        ] = Template("{input_image.stem}_mask_{row_index}.png")
        cell_count: Annotated[int, GUIMeta(
            display_name="Cell count",
            description="Number of cells detected in the image.",
        )]

    def process_row(self, arguments: Arguments) -> Outputs | list[Outputs]:
        ...
```

In this example:
- `input_image` has `Connectable.BY_DEFAULT` with `display_name="Input image"` — the pin is visible and the GUI shows a friendly label and tooltip.
- `diameter` uses the default `NOT_BY_DEFAULT` with a slider range of 0–500, step 0.5, in the **general** tab.
- `model_type` uses the default `NOT_BY_DEFAULT`, in the **general** tab — rendered as a text field or dropdown, pin available via checkbox.
- `flow_threshold` is in the **advanced** tab — hidden from the main view, accessible via an "Advanced" tab.
- `use_gpu` is **never connectable** (`NEVER`), in the **gpu** tab — grouped with other GPU-related settings.
- Outputs (`mask`, `cell_count`) carry `display_name` and `description` so the GUI can label output pins and provide tooltips.

**Grouping behaviour:** A GUI frontend collects all fields sharing the same `group` value and displays them together (e.g. as tabs, collapsible sections, or accordion panels). Fields with `group=None` belong to an implicit default group. The ordering of groups is determined by first appearance in the `Inputs` declaration.

**Extracting GUIMeta:** Frontends and introspection utilities use `typing.get_args()` to retrieve `GUIMeta` from `Annotated` types:

```python
import typing

def get_gui_meta(annotation) -> GUIMeta | None:
    """Extract GUIMeta from an Annotated type, if present."""
    if typing.get_origin(annotation) is typing.Annotated:
        for arg in typing.get_args(annotation)[1:]:
            if isinstance(arg, GUIMeta):
                return arg
    return None
```

**Compatibility with image fields and ImageShared:** File-based image fields use `Annotated[Path, ImageSpec(...)]`, optionally with a `GUIMeta(...)` metadata entry. `ImageShared(...)` returns `Annotated[SharedArray, ImageSpec(...), GUIMeta(...)]` when `gui=` is supplied and always includes an implicit `formats={"memory"}` constraint. Data input fields (image paths, required columns) should use explicit `GUIMeta(connectable=Connectable.BY_DEFAULT)` to make their pins visible by default.

**Runtime behavior:** `GUIMeta` is purely declarative metadata — it has no effect on validation, execution, caching, or hashing. The orchestrator and worker environments ignore it entirely. It exists solely for GUI frontends to render appropriate widgets, labels, tooltips, path pickers, and port visibility.

### 3.6 Arguments and Column References

*Module: `bioimageflow_core.arguments` (Arguments), `bioimageflow.node` (ColumnRef)*

#### The `Arguments` Object

When the engine dispatches work to a tool, it constructs an `Arguments` namespace. For `ProcessingTool`, one `Arguments` per row containing all resolved input values and output template paths. For `DataFrameTool`, a single `Arguments` containing the tool's constant parameters. Fields declared as `Path` or `Annotated[Path, ...]` are absolute runtime paths by the time the tool receives them.

The tool accesses values via attribute access: `arguments.input_image`, `arguments.diameter`, `arguments.mask`.

```python
from difflib import get_close_matches as _get_close_matches

class Arguments:
    """
    Lightweight namespace for passing resolved values to tool methods.
    Constructed from a dict; supports attribute access.
    Provides helpful error messages on typos via __getattr__.
    """
    def __init__(self, **kwargs):
        self.__dict__.update(kwargs)

    def __getattr__(self, name):
        available = [k for k in self.__dict__ if not k.startswith('_')]
        close = _get_close_matches(name, available, n=3, cutoff=0.6)
        msg = f"Arguments has no field '{name}'."
        if close:
            msg += f" Did you mean: {', '.join(close)}?"
        else:
            msg += f" Available fields: {', '.join(sorted(available))}"
        raise AttributeError(msg)
```

#### Column References (`ColumnRef`)

`ColumnRef` is created by subscripting a Node: `node["column_name"]`. It binds a specific upstream column to a tool input field. `ColumnRef` is internal to the orchestrator — workflow developers create it implicitly via `node["col"]`, never importing it directly.

```python
@dataclass(frozen=True)
class ColumnRef:
    """References a specific column from a specific upstream node."""
    node: "Node"
    column: str
```

**Shorthand rule:** When a bare Node (not a ColumnRef) is passed as a keyword argument `field=node`, it is equivalent to `field=node["field"]` — the engine looks for a column with the same name as the input field. If no such column exists, a `ColumnNotFoundError` is raised at graph construction time with a clear message listing available columns.

### 3.7 Merge via DataFrameTool

When a tool needs data from multiple upstream sources, the DataFrames must be explicitly combined using a DataFrameTool node. There is no implicit merge mechanism on ProcessingTool — every multi-source combination is a visible step in the DAG.

**ProcessingTool** receives inputs from individual column references (`node["col"]`). When references come from multiple upstream nodes, the engine aligns values by index (see [Section 5.3](#53-dataframe-semantics)). The upstream nodes must share a common lineage — if they are from unrelated branches (e.g., two independent `load_images` calls), the engine raises `IndexAlignmentError` and the user must insert a merge DataFrameTool.

**Usage:**

```python
from bioimageflow_common_tools import CrossJoin, JoinOnColumn

# Combinatorial pairing
paired = CrossJoin()(set_a, set_b)
results = compare(image_a=paired["path_left"], image_b=paired["path_right"])

# Parameterized join on a specific column
merged = JoinOnColumn()(patients, scans, join_column="patient_id", how="left")
analysis = analyze(image=merged["scan_path"], age=merged["age"])
```

Custom merge strategies are simply DataFrameTool subclasses that override `merge_dataframes`. The signature is `(self, dfs: list[DataFrame], arguments: Arguments) -> DataFrame`.

### 3.8 Import Conventions

ProcessingTool dependencies (those specific to the tool, not in `bioimageflow-core`) are imported **inside** `process_row` / `process_batch`, not at module level. This prevents `ModuleNotFoundError` when the tool class is loaded in contexts where the tool's heavy dependencies are not installed.

For IDE support, use `TYPE_CHECKING`:
```python
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import cellpose.models  # Visible to IDEs and type checkers, not imported at runtime
```

Imports from `bioimageflow-core` (e.g., `ImageSpec`, `Arguments`, `IOModel`) can be at module level since the package is always available and only carries worker-safe dependencies.

DataFrameTool definitions import from `bioimageflow` and run exclusively in the main process, so they have full access to Pandas and any main-process library at module level:
```python
from bioimageflow import DataFrameTool
from bioimageflow_core import IOModel, Arguments
import pandas as pd  # Available — DataFrameTool runs in main process only
```

### 3.9 Image I/O

*Module: `bioimageflow_core.io`*

Image I/O uses a **pluggable dispatch** pattern. The tool provides its own file reader/writer; `bioimageflow-core` handles the dispatch between file paths and shared memory references without depending on image IO libraries.

```python
from contextlib import contextmanager
from collections.abc import Iterator

@contextmanager
def load_image(
    source: Path | str | SharedArray,
    *,
    file_reader: Callable[[Path], Any],
) -> Iterator[Any]:
    """
    Dispatch between file and shared memory sources.

    - Path or str: delegates to file_reader (provided by the tool) and yields
      the loaded object.
    - SharedArray: maps an admitted numeric backing file and yields a zero-copy
      NumPy view. Live arrays and derived views retain the mapping.
    """
    if isinstance(source, SharedArray):
        from bioimageflow_core.shm import open_shared_array
        with open_shared_array(source) as array:
            yield array
    else:
        yield file_reader(Path(source))

def save_image(
    destination: Path | str,
    data: Any,
    *,
    file_writer: Callable,
) -> None:
    """Save image data to disk using the provided writer."""
    file_writer(Path(destination), data)
```

**Usage in a ProcessingTool:**
```python
def process_row(self, arguments: Arguments) -> Outputs | list[Outputs]:
    import imageio.v3 as iio
    from bioimageflow_core.io import load_image, save_image

    # The tool provides its own reader/writer — bioimageflow-core only dispatches
    with load_image(arguments.input_image, file_reader=iio.imread) as image:
        result = some_processing(image)
    save_image(arguments.mask, result, file_writer=iio.imwrite)

    return self.Outputs(mask=arguments.mask, cell_count=42)
```

Tools that do not need the Path/SharedArray dispatch can skip `load_image` entirely and call their own I/O libraries directly.

### 3.10 Tool Packaging and Versioning

*Module: `bioimageflow.tool_loader`*

Tools are distributed as standard Python packages. The package version participates in result-key material for caching (see [Section 6.1](#61-result-key)). When a tool's package version changes, cached results for that tool are automatically invalidated.
First-party BioImageFlow packages are released independently, so package references must use versions allowed by each distribution's declared compatibility requirements.

#### Installed generation lifetime

Installed tool code and controller dependencies remain fixed between controlled installation, invalidation and process-restart boundaries.
First admission validates the selected distribution/version, contained complete RECORD and declared compatibility, then retains the actual package bytes, classes and finite executable-source identity in a process-owned generation.
Warm class lookup, planning and dispatch reuse those admitted facts without rehashing RECORD members, reconstructing global package ownership or repeatedly comparing installed bytecode with disk sources.
The application distribution/import inventory is captured once per process; replacing controller dependencies requires restart, including a dependency retained from another tool store.
Compatibility and deterministic lazy dependency selection still apply at first admission.

`Workflow.from_dict(..., tool_store_path=...)` selects the same tool-store authority for all packaged tools in a recursive graph, without adding a serialized field or scientific cache-key input.
`unload_versioned_package(package, version, store_path=None)` and atomic `unload_versioned_packages(selections, store_path=None)` are the explicit SDK retirement boundary.
Physical package removal uses `versioned_package_mutation(selections, store_path=...)` to retire the same batch and block re-admission of its scoped namespaces until the mutation finishes, including across an asynchronous filesystem operation.
The batch validates every selection, selected store and active operation before retiring any generation.
Retirement refuses active materialization, computation and stepped-operation ownership instead of cancelling the run or removing its files; successful retirement removes only that generation's namespaces and selected-root admission.
A later load admits current content afresh, and a retired class cannot acquire new execution authority without reload/recompilation.
The same package/version selected from a different canonical store refuses while the original namespace remains resident; callers must retire the old selection safely before switching.
Canonical store paths and process-local generation counters govern ownership and never enter scientific keys.

Editable/unmanaged sources retain fresh finite capture at admission; represented helper and inherited source owners participate in the captured identity.
Captured bytes and content-derived module identities connect execution to that source snapshot, while unchanged source analysis may reuse a bounded cache keyed by exact bytes and interpreter contract.
An admitted run retains its captured bytes; a later supported edit is captured for the next run.
Arbitrary in-place installed-file edits, live external package-manager changes and monkeypatching are unsupported until explicit reload/restart; no continuous detection is promised.
This lifetime model does not weaken archive containment, initial package integrity, portable declaration validation, exact upstream cache-record selection or record-corruption checks.

#### Basic OMERO Transfer Package

`bioimageflow-omero-tools` exposes `bioimageflow_omero_tools.omero.OmeroDownloadDataset` and `OmeroUploadImage` as mapped `ProcessingTool` classes.
Its host dependency is Core `>=0.6.0,<0.7`; OMERO, Ice, keyring and image libraries are imported only inside worker operations.
Both tools require explicit non-secret `host`, `username`, `port` (default `4064`) and positive `dataset_id` inputs.
The worker reads the password from the local keyring service `bioimageflow-omero` using the key `{host}:{port}:{username}`.
Passwords and session UUIDs must not enter tool inputs, outputs, templates, package source, result-key material or forwarded SDK diagnostics.
The platform may populate the three connection fields from a saved Settings connection when creating a node; generic callers supply the same public fields without a platform import or hidden registry mutation.

Download writes one owned OME-TIFF per dataset image using numeric dataset/image IDs in paths, and returns its image path, IDs, original image name, complete `TCZYX` shape, axes and dtype.
All channels, timepoints and Z planes are retained; supported scalar dtypes are `int8`, `uint8`, `int16`, `uint16`, `int32`, `uint32`, `float32` and `float64`.
Upload accepts one unambiguous scalar TIFF/OME-TIFF series, or one grayscale uint8/uint16 or RGB/RGBA uint8 PNG image; palette PNG, implicit transparency keys, animations, ambiguous TIFF axes, multiple series and unsupported dtypes are refused before remote mutation.
PNG color and alpha samples become separate OMERO channels without numeric conversion.
Upload supports an optional image name, description and string-to-string map annotation and returns the created image/dataset/annotation IDs.
This is a pixel transfer, not a Bio-Formats fileset importer: acquisition metadata, physical units, channel labels, color interpretation and original source bytes are not copied automatically.

Normal result caching reuses the previously captured snapshot or uploaded object IDs.
Callers use the normal force/cache-refresh execution controls for an intentional new upload or refreshed remote snapshot; no artificial operation-token input is provided.
Each transfer owns and closes its session, uses finite Ice connection/call timeouts, suppresses SDK session diagnostics only for its active scope and restores its own logging filters afterward, including overlapping calls.
Local output cleanup never removes a pre-existing path; remote rollback only attempts deletion of object IDs actually returned to that invocation.
Rollback diagnostics retain those exact owned kind/ID pairs and explicitly qualify deletion as unverified, because the public SDK's finite wait may return without terminal deletion evidence.
OMERO upload is not transactional: an SDK/server failure before an ID is returned can leave an incomplete remote object, and no name-based or unrelated-object deletion is attempted.

The public `EnvironmentSpec` selects a pinned CPython 3.12 recipe with OMERO.py 5.23.0 and the official Ice 3.6.5 wheel for macOS arm64/x86_64 or glibc Linux x86_64 (glibc >=2.28).
The recipe uses ordinary pip requirements and one direct wheel reference, without environment markers or installer flags.
Other worker platforms are explicitly unsupported.
Recipe selection occurs at import, so discovery of this package is also restricted to those supported host platforms.
Recipe declaration tests and fake-service pixel/session tests do not establish worker provisioning, an accessible OS keyring backend, server compatibility or live roundtrip success; those require separate managed-worker and owned-object integration validation.


#### Package Structure Requirements

Tool packages **must use relative imports** for all intra-package references. This is critical for the versioned loading mechanism to work correctly:

```python
# Correct — relative imports
from .gaussian import GaussianSmooth
from .utils.filters import apply_filter

# Wrong — absolute imports break versioned loading
from simpleitk_tools.gaussian import GaussianSmooth
from simpleitk_tools.utils.filters import apply_filter
```

**Why:** When multiple versions are loaded, each lives under a scoped namespace (e.g., `simpleitk_tools__1_0_0`). Relative imports resolve within the correct scoped namespace. Absolute imports bypass the scoping and resolve to whichever version was loaded first (or to the canonical name if registered), silently mixing code from different versions.

This applies everywhere: `__init__.py`, tool modules, workflow factories, and utility modules.

#### Tool Store

Tool packages are installed in a **tool store** — a directory that holds versioned copies of each package. The default resolution order is `BIOIMAGEFLOW_TOOL_STORE`, then `BIOIMAGEFLOW_HOME/tool_packages`, then `~/.bioimageflow/tool_packages`. Multiple versions of the same package coexist as distinct directory trees:

```text
~/.bioimageflow/tool_packages/
  simpleitk_tools/
    1.0.0/
      simpleitk_tools/           # full Python package tree
        __init__.py
        gaussian.py
        base.py
        utils/
          __init__.py
          filters.py
    2.0.0/
      simpleitk_tools/
        __init__.py              # different code
        gaussian.py
        ...
```

Packages are installed via `<orchestrator-python> -m pip install --target <dir> simpleitk-tools==X.Y.Z`.
`ensure_installed(..., install_dependencies=False)` and `ToolRegistry.install_package(..., install_dependencies=False)` add `--no-deps` for hosts that provide compatible main-process package dependencies.
The default installs declared dependencies, including PEP 723 and workflow auto-install paths.
For packages that keep ProcessingTool-only requirements in `EnvironmentSpec`, those requirements are provisioned in Wetlands worker environments rather than through tool-store installation.
The Direct test backend executes ProcessingTools in the current interpreter, so its test environment must provide their execution dependencies explicitly.
This tool-store operation is intentionally independent of the Wetlands 2 environment lifecycle.
Set `BIOIMAGEFLOW_TOOL_STORE` when a workflow needs an explicit shared or project-local store.

Installation readiness admits the requested canonical distribution name and version, its RECORD integrity and concrete recorded import-member resolution under the selected target root; directory existence alone is not readiness.
Import-package identifiers and PEP 440 version selectors are validated before directory creation or pip; prerelease/local versions remain valid, and a package child resolving outside the selected store is refused without altering its files.
The explicitly selected store may itself resolve to a configured location; this does not authorize escaping links beneath it.
A validated completed installation is reused without another pip invocation.
An incomplete, wrong-version or foreign occupied target is refused with a `ValueError` identifying the requested package, version and target, without running pip or replacing/deleting its preexisting files.
Fresh installations write to unique task-owned staging, validate readiness there, then publish the complete tree atomically without replacing an existing target.
A publication collision raises `FileExistsError` and preserves the winner, including an empty directory created by another owner.
Failed pip installation retains its detailed `RuntimeError` and original cause; failure cleanup removes only that attempt's owned staging, not an occupied final target or another attempt's files.
This installation admission resolves the import member without executing its initializer; actual loading and construction remain subsequent gates that preserve preexisting namespace owners and do not sandbox arbitrary trusted initializer effects.
This bounded requested-distribution readiness is distinct from the selected primary-content admission in Section 5.2 and does not establish full transitive dependency closure.

#### Versioned Loading

`load_versioned_package(package, version, store_path)` loads a tool package from the tool store into an **isolated namespace** in `sys.modules`. The package is scoped under a synthetic name (e.g., `simpleitk_tools__1_0_0`) so that two loads of the same package at different versions produce **distinct class objects** that share `bioimageflow-core` base classes (since those come from the orchestrator's own environment).

```python
from bioimageflow import load_versioned_package

v1 = load_versioned_package("simpleitk_tools", "1.0.0")
v2 = load_versioned_package("simpleitk_tools", "2.0.0")

# Two distinct class objects
assert v1.GaussianSmooth is not v2.GaussianSmooth

# Both are subclasses of ProcessingTool
assert issubclass(v1.GaussianSmooth, ProcessingTool)
assert issubclass(v2.GaussianSmooth, ProcessingTool)

# Both can coexist in the same workflow
with Workflow(storage_path="./results") as wf:
    smooth_v1_result = v1.GaussianSmooth()(input_image=raw["path"], sigma=1.0)
    new_result = v2.GaussianSmooth()(input_image=raw["path"], sigma=1.0)
    results = wf.compute(smooth_v1_result, new_result)
```

The loading mechanism:

1. Creates a top-level module entry in `sys.modules` under the scoped name with `submodule_search_locations` pointing at the versioned directory.
2. Installs a temporary meta-path import hook so that relative imports within the package (e.g., `from .gaussian import GaussianSmooth`) resolve to the versioned directory under the scoped namespace.
3. Executes the package's `__init__.py`, which triggers all `from .xxx import ...` chains.
4. Materializes public exports declared in `__all__` by resolving each name with `getattr(package_module, name)`. This supports package-level lazy exports implemented with `__getattr__`, as long as each public export can be imported in the orchestrator process.
5. Stamps every `BaseTool` subclass found in the loaded modules with metadata: `_bif_package`, `_bif_package_version`, `_bif_canonical_module`.

A cached version-scoped namespace belongs to its selected store root; a same-name/version request from another root refuses rather than substituting or evicting the previously loaded package.
Cached package members are admitted against their actual selected module locations before returning the package.
Loading captures the selected finite Python members and imports their admitted bytes without substituting timestamp-valid cached bytecode.
Before reusing a resident namespace, the loader compares represented class, constructor and scientific callback owners with their selected member bytes; a concrete stale or unproven owner refuses without unloading or replacing that namespace.
Failed initialization, public-export materialization or class stamping removes only new scoped modules and the import-path entry introduced by that attempt, preserving preexisting module/path ownership and leaving the store files intact.
Trusted package Python can have its own side effects; this cleanup is not a sandbox or a claim to undo arbitrary initializer effects.

This works transparently for all tool types:

- **ProcessingTools**: Loaded as real subclasses with real `process_row`/`process_batch`. `inspect.getfile()` returns the versioned path. Wetlands dispatch works unchanged.
- **DataFrameTools**: Loaded as real subclasses with real `transform()`/`merge_dataframes()`. They execute in the main process as usual.
- **Workflow factories**: reusable workflow modules import versioned tools normally and return a fresh `Workflow`; workflows are not tool classes.

#### Version Metadata

Every tool class loaded from the tool store carries three attributes stamped by the loader:

| Attribute | Description |
|-----------|-------------|
| `_bif_package` | Package name (e.g., `"simpleitk_tools"`) |
| `_bif_package_version` | Package version (e.g., `"1.0.0"`) |
| `_bif_canonical_module` | The canonical (unscoped) module path (e.g., `"simpleitk_tools.gaussian"`) |

The `get_tool_package_info(tool)` helper returns `(package, version, canonical_module)` for any tool class or instance. For tools not loaded from the tool store, it returns `(None, None, tool.__module__)`.

The `get_tool_version()` function (used by the cache system) checks `_bif_package_version` first, falling back to `importlib.metadata` and file mtime for non-versioned tools.

#### Resolving Tool Classes

`resolve_tool_class(package, version, canonical_module, class_name)` finds a tool class within a loaded versioned package. It maps the canonical module path (e.g., `simpleitk_tools.gaussian`) to the scoped module (`simpleitk_tools__1_0_0.gaussian`) and retrieves the class by name. This is used by `Workflow.load()` to reconstruct nodes from serialized JSON.

#### Cleanup

`unload_versioned_package(package, version)` removes the selected scoped package entries and canonical aliases pointing to those module objects, without purging unrelated third-party dependencies.
After unloading, `load_versioned_package` for the same version loads fresh module and class objects.

#### Transitive Dependencies

Scoped tool classes do not imply independently isolated ordinary third-party dependencies.
Controller/local `selected_installation` admission permits already loaded dependencies only when actual distribution membership and version are compatible with the selected installation and applicable declared requirements; unequal or unknown ownership is refused without replacing the foreign modules.
Selected-root loading, initialization and tool callbacks use a shared locked context that temporarily exposes the installation path and restores the caller's `sys.path` on success or failure; trusted relative imports/helpers/assets remain available.
With `install_dependencies=False`, dependencies supplied by the host remain subject to applicable declaration and ownership checks rather than being copied into the tool store.
Managed `managed_runtime` admission resolves dependencies in the actual child environment and validates active imported membership and applicable requirements; it does not prepend the whole controller installation as a dependency fallback or require inactive package-wide dependencies solely because they appear in metadata.
New lazy imports are validated before successful publication, while a primary tool exception remains the primary failure.
These checks preserve preexisting namespace owners and report observed dependency authority, but do not solve environments, attest all transitive dependency bytes, isolate external Python threads or sandbox arbitrary initializer/global mutations.

#### Shareable Workflow Scripts (PEP 723)

Workflow scripts can declare their tool dependencies using [PEP 723](https://peps.python.org/pep-0723/) inline script metadata. This makes scripts fully self-contained and shareable — a recipient can run the file directly, and missing packages are installed automatically.

```python
# /// script
# dependencies = [
#   "simpleitk-tools==1.0.0",
#   "cellpose-tools==2.3.1",
# ]
# ///

from bioimageflow import Workflow, require_tool_packages, configure_wetlands
# Optionally configure wetlands
configure_wetlands(root="./wetlands")

# Parse PEP 723, install missing packages into tool store, load all
require_tool_packages(__file__)

# Normal imports work — no scoped names needed
from simpleitk_tools import GaussianSmooth
from cellpose_tools import CellposeSegmenter

with Workflow(storage_path="./results") as wf:
    raw = FileLoader()(path="./data")
    smoothed = GaussianSmooth()(input_image=raw["path"], sigma=2.0)
    cells = CellposeSegmenter()(input_image=smoothed["output"])
    wf.compute(cells)
```

`require_tool_packages(script_path, *, store_path=None, auto_install=True)` does the following:

1. **Parses PEP 723 metadata** from the given script file. Extracts the `dependencies` list from the `# /// script` TOML block.
2. **Requires exact version pins** (`==`). Flexible specifiers like `>=1.0` or `~=1.0` are rejected with a `ValueError` — reproducibility demands pinned versions.
3. **Normalizes package names**: converts PyPI names to Python module names (`simpleitk-tools` → `simpleitk_tools`).
4. **Auto-installs missing packages** into the tool store via the orchestrator interpreter's `python -m pip install --target`. Set `auto_install=False` to raise `FileNotFoundError` instead.
5. **Loads each package** via `load_versioned_package()`.
6. **Registers canonical names** in `sys.modules`: copies every scoped entry (e.g., `simpleitk_tools__1_0_0.gaussian`) to its canonical equivalent (`simpleitk_tools.gaussian`). This enables standard `from simpleitk_tools import GaussianSmooth` syntax.

This is safe because PEP 723 declares exactly one version per package — there is no ambiguity about which version to bind to the canonical name. For the advanced case of loading two versions of the same package simultaneously, use `load_versioned_package()` directly.

#### Auto-Install on JSON Load

`Workflow.load()` also auto-installs missing versioned packages.
When a serialized workflow references `tool_package` and `tool_package_version`, the loader checks the tool store and installs through the orchestrator interpreter if the package is absent.
This means both `.py` scripts and `.json` workflow files are self-resolving when that environment provides `pip`.

### 3.11 Tool Registry

`ToolRegistry` is the public, stateful index for tool classes loaded from versioned packages and for custom tools embedded in a workflow export. It is the surface GUIs and other host applications should use to enumerate and resolve tools — it wraps `load_versioned_package`, `resolve_tool_class`, workflow custom-tool discovery, and the schema serializers behind a single object so consumers do not have to rebuild metadata serialization or package-resolution layers themselves.

The registry deliberately separates **install** (slow, network-bound) from **register** (fast, in-process index lookup):

```python
from bioimageflow import ToolRegistry, ToolMetadata

reg = ToolRegistry()                                 # uses default tool store path
reg.install_package("cellpose_tools", "2.3.1")       # network: installs via host Python
metas: list[ToolMetadata] = reg.register_package(    # fast: loads + indexes already-installed pkg
    "cellpose_tools", "2.3.1"
)

reg.get_class("CellposeSegmenter")                   # type | None
reg.get_metadata("CellposeSegmenter")                # ToolMetadata | None
reg.get_class(                                      # exact package identity
    "CellposeSegmenter", package="cellpose_tools", version="2.3.1"
)
reg.list_tools()                                     # list[ToolMetadata] in registration order
reg.forget("CellposeSegmenter")                      # drop from index; no-op if absent
```

`register_package` raises `FileNotFoundError` when the package is not present in the store — it never reaches for the network. Callers that validate on every keystroke must call `register_package` on hot paths and `install_package` only from explicit user actions.
Hosts providing compatible dependencies may call `reg.install_package("cellpose_tools", "2.3.1", install_dependencies=False)` to pass `--no-deps` to pip.
The `install_dependencies` flag affects only pip installation; registration still loads and validates the installed package separately.

For workflow-specific custom-tool discovery, a host may register bundled tools in a registry it owns and scopes to that workflow or project:

```python
metas = reg.register_workflow(workflow)      # live Workflow object
metas = reg.register_workflow(workflow_data) # exported workflow dict
```

`register_workflow` discovers only custom tools carried by that workflow export or project context.
It does not install or register package tools; call `register_package` for package references.
For exported dicts, discovery uses the `custom_sources` archive table written by `Workflow.export()`.
Registration is optional discovery, not a replacement for a node's explicit package or source binding.
Hosts may serialize metadata from the actual resolved node class without adding that class to a shared catalog.
Name-only lookups return the most recently registered matching class; use package/version and, when necessary, module qualifiers to select an exact registered identity.
Same-named source-bound nodes must retain their explicit source identity independently of catalog lookup.
Registration validates each concrete tool kind without provisioning models or optional runtimes.
Abstract ProcessingTool families are excluded, while concrete dynamic DataFrameTools without Outputs remain discoverable.
All metadata for a registration is staged before publication; a malformed schema publishes none of that registration.
`ToolMetadata.outputs_state` distinguishes known declarations from dynamic output schemas, and returned nested metadata/default values are detached from registry authority.
Failed declaration introspection reports unavailable/invalid schema rather than successful empty inputs/outputs; returned metadata/default snapshots do not expose mutable registry authority.

`ToolMetadata` is a frozen dataclass:

| Field | Type | Description |
|-------|------|-------------|
| `package` | `str` | Package import name (e.g. `"my_tools"`). |
| `version` | `str` | Pinned package version. |
| `module` | `str` | Canonical module path (not the scoped `__1_0_0` variant). |
| `class_name` | `str` | The tool class name as written in source. |
| `inputs_schema` | `dict[str, Any]` | Output of `serialize_input_schema(cls)`. |
| `outputs_schema` | `dict[str, Any]` | Output of `serialize_output_schema(cls)`. |
| `display_name` | `str` | The class's `display_name` attribute, or `class_name`. |
| `row_consumption` | `str \| None` | `"mapped"` or `"collective"` for processing tools; `None` for DataFrame tools. |
| `tags` | `tuple[str, ...]` | The class's `tags` attribute (empty tuple if none). |

The registry indexes `BaseTool` subclasses only; abstract base classes are excluded. Multiple versions of the same package can be registered because `resolve_tool_class` keys on the scoped module, not the class name alone.

### 3.12 Project-Local Custom Tools

A project may define custom `ProcessingTool` or `DataFrameTool` classes in a project-local `tools/` package and reusable workflow factories alongside them.
These tools do **not** need to be promoted to a versioned tool package merely to make a workflow shareable.
The reusable project-authoring layout below is distinct from a host's workflow-owned archive materialization.
The BioImageFlow platform imports editable archive sources into `<workflow-directory>/tools/<source-id>/`, with source identity and module layout recorded in `module.json`; it owns their persistence and recursive copying.
The library's transient `Workflow.load()` materialization remains a separate supported capability.

Recommended layout:

```text
workspace/
  workflows/
    segmentation/
      workflow.json
      results/
  tools/
    download_images.py
    measure_spots.py
    utils.py
    data/
      small_runtime_asset.json
  tests/
    test_tools.py
      tiny_input.csv
```

Rules:

- Tool classes live under `tools/` and workflows import them from concrete modules, for example `from tools.download_images import DownloadImages`.
- `tools/` may omit `__init__.py` on supported Python versions.
  If a workflow adds `tools/__init__.py` as a regular package marker, it must be empty or limited to a docstring.
  Do not use eager barrel exports such as `from .some_tool import SomeTool` in `tools/__init__.py`, because a worker importing one tool module executes the package initializer first and should not need dependencies for unrelated tools.
- Helper modules, package constants, and small runtime assets needed by custom tools may also live under `tools/`. Use relative imports inside `tools/` so both the main process and workers can import the bundled package.
- Custom tools must have tests. Minimum coverage is schema serialization / validation plus one small execution test per custom tool behavior. Add integration coverage for tools that touch the workflow graph, output templates, environments, or workflow boundaries.
- Committed test fixtures live under `tests/data/` and must be small. Generated outputs, caches, and downloaded files live under pytest temporary directories or the workflow `storage_path`.
- Platform-created workflows use `<workflow-directory>/results/`, for example `workspace/workflows/<workflow-id>/results/`.
- Runtime storage is supplied when materializing the workflow and never enters the workflow graph or portable archive.
- Static assets may be committed under `tools/data/` when they are small and intrinsic to the custom tool. Large binaries, trained models, downloaded datasets, and generated artifacts must be declared as dependencies, downloaded at runtime, or generated by the workflow.

Export behavior:

- `Workflow.export(path)` calls `to_dict(include_custom_tools=True)` and writes
  a top-level `custom_sources` list containing a bundle for each used
  project-local `tools/` directory.
- The bundle preserves relative paths under `tools/` and includes file hashes plus an overall bundle hash. Generated/cache files such as `__pycache__`, `.pyc`, `.pytest_cache`, and hidden temp files are excluded. Export fails for unexpectedly large files.
- Tool nodes reference an embedded `tools/` bundle with `source_module`; nested graphs share the same archive-level source table.
- `Workflow.load(path, storage_path=...)` validates the embedded bundle hash, materializes the `tools/` tree into a scoped temporary Python package, and resolves the class from that package before attempting package or normal import resolution.
- Directory-bundle package namespaces derive from the explicit logical source ID and complete verified content hash using a bounded digest.
  Different verified content under the same logical ID resolves to a distinct executable package; previously loaded workflows retain their own relative helpers, runtime assets and captured exported bytes.
  Logical archive IDs and canonical module references remain independent of the private materialization namespace.
- `ToolRegistry.register_workflow(workflow_or_data)` optionally discovers project-local custom tools from either a live `Workflow` or an exported workflow dict for a host-owned discovery registry (see [§3.11](#311-tool-registry)).

---

## 4. Workflow Definition and Graph Engine

### 4.1 Workflow Construction

**Accepted target — S02/S03:** Definition mutation and live execution have separate authorities.
Callable invocation captures its independent definition, omitted defaults and per-environment configuration before the invocation escapes.
Root compute, explicit-target compute and compute_steps additionally capture one effective execution definition before setup or run-visible effects; supplied values and selected targets are mapped into that capture, while callbacks, cancellation, engine reservations, managers and result owners remain separately bound runtime authority.
The same captured effective defaults feed validation, arguments and scientific parameter identity; later class-default, binding or configuration changes affect later admissions only.
Captured Inputs/Outputs facades detach their declaration mapping and omitted defaults on the tool instance; they do not replace its executable class.
Each captured node retains the exact declared output-class authority separately from its detached output-validation facade.
Direct row and batch callbacks may return that original declared `Outputs` class or its nominal subclasses, including through a module-global alias, as well as the captured facade or an exact-field plain dictionary.
The nominal gate never grants authority to an independently defined or loaded class merely because its name or fields match.
Field order, requiredness, templates, defaults and scientific value validation use only the captured declaration, never the live nominal class's mutable annotations or defaults.
Repeated capture preserves nominal authority while recapturing its corresponding facade; explicitly replacing `Outputs` captures the new declared class instead.
Before Direct callbacks, a finite admission compares the retained nominal declaration and supported class defaults with that captured facade and refuses drift.
This conservative check also applies to callbacks constructing `self.Outputs`; it does not synchronize external writers or freeze arbitrary module globals.
A previously admitted captured cache record can be returned without invoking a callback or this dispatch check; nominal-default comparison is not additional proof of arbitrary scientific global-state closure.
Semantic value capture preserves bound references and their owners without opening array storage or copying runtime locks.
The carried tool class/origin selector remains the original executable identity; independently copied environment recipes do not turn that selector into verified executable-content closure.
A rejected ordinary construction stages names, registration, symbolic targets and dependency replacement without publishing any of them.
Explicit diagnostic editing may retain incomplete state with scoped errors, but unresolved construction diagnostics refuse execution before effects.

Users build workflows by calling tools as functions. Each call returns a **Node** — a lazy promise of future computation. Nodes form a DAG implicitly through their data dependencies. The calling convention differs by tool type: `ProcessingTool` takes keyword arguments (column references, node shorthand, or constants); `DataFrameTool` takes positional arguments (upstream nodes) and keyword arguments (parameters).

```python
# --- Instantiate tools ---
load_images = FileLoader()
extract_metadata = ColumnRegex()           # DataFrameTool
filter_quality = FilterRows()              # DataFrameTool
segment = CellposeSegmenter()             # ProcessingTool
analyze = Stats()                          # ProcessingTool

# --- Build the graph (no computation happens here) ---

# 1. Source node
raw_images = load_images(path="./data")

# 2. DataFrameTool: extract metadata from filenames (positional upstream)
with_metadata = extract_metadata(
    raw_images,
    column_name="filename",
    regex=r"(?P<patient>\w+)_(?P<slice>\d+)"
)

# 3. DataFrameTool: filter rows (positional upstream)
good_images = filter_quality(with_metadata, column_name="quality", min=0.5)

# 4. ProcessingTool: segmentation (explicit column reference)
masks_30 = segment(input_image=good_images["path"], diameter=30)

# 5. Branching: reuse the same upstream with different params
masks_50 = segment(input_image=good_images["path"], diameter=50)

# 6. Downstream: reference columns from different ancestor nodes
results = analyze(image=good_images["path"], mask=masks_30["mask"])

# --- Execution ---
# Traces back: results -> masks_30, good_images -> ... -> raw_images
# masks_50 is NOT computed because results doesn't depend on it
final_df = results.compute()
```

**Compound patterns (init + compute):** By chaining a `DataFrameTool` before a `ProcessingTool`, users achieve the equivalent of Fractal's compound tasks — the DataFrameTool reshapes the DataFrame (deciding what to process and how), and the ProcessingTool processes each row in parallel:

```python
# DataFrameTool: pair each image with its reference (init phase)
prepare = PrepareRegistration()
paired = prepare(raw_images, acquisition=0)

# ProcessingTool: register each image to its reference (compute phase)
register = RegisterImage()
registered = register(input_image=paired["image_path"], reference=paired["reference_path"])
```

**ProcessingTool as source node (isolated file discovery):**

```python
from pathlib import Path

from bioimageflow_core import Arguments, EnvironmentSpec, IOModel, ProcessingTool, RowConsumption

class DicomLoader(ProcessingTool):
    """List DICOM files and extract metadata — requires pydicom, isolated from main process."""
    display_name = "DICOM Loader"
    row_consumption = RowConsumption.MAPPED
    environment = EnvironmentSpec(name="dicom", dependencies={"conda": ["pydicom==3.0.1"]})

    class Inputs(IOModel):
        directory: str

    class Outputs(IOModel):
        path: Path
        patient_id: str
        modality: str

    def process_row(self, arguments: Arguments) -> list[Outputs]:
        import pydicom
        from pathlib import Path
        results = []
        for f in Path(arguments.directory).glob("**/*.dcm"):
            ds = pydicom.dcmread(f, stop_before_pixels=True)
            results.append(self.Outputs(
                path=f, patient_id=ds.PatientID, modality=ds.Modality
            ))
        return results

# Used as a source node — no upstream references, only constants
dicoms = DicomLoader()(directory="/data/hospital/")
segmented = segment(input_image=dicoms["path"])
```

**Multi-source workflow with explicit merge:**

```python
from bioimageflow_common_tools import CrossJoin, JoinOnColumn

mri = load_images(path="./mri/")
ct = load_images(path="./ct/")
patients = load_csv(path="patients.csv")

# Extract patient IDs from filenames
mri_meta = column_regex(mri, column_name="filename", regex=r"(?P<patient_id>\w+)_mri")
ct_meta = column_regex(ct, column_name="filename", regex=r"(?P<patient_id>\w+)_ct")

# Parameterized merge: join on patient_id
paired = JoinOnColumn()(mri_meta, ct_meta, join_column="patient_id", suffixes=("_mri", "_ct"))

# Enrich with patient metadata
enriched = JoinOnColumn()(paired, patients, join_column="patient_id", how="left")

# Process each pair — explicit column references, no ambiguity
registered = register(
    fixed=enriched["path_mri"],
    moving=enriched["path_ct"],
    patient_age=enriched["age"]
)
```

### 4.2 Nodes and Edges

- **Nodes** wrap a tool instance and its configuration (explicit arguments). Each node has a unique **node name** — either user-provided via `name=` in `__call__` or auto-generated from the tool class name and a counter (e.g., `CellposeSegmenter_1`, `CellposeSegmenter_2`). Node names must be unique within a Workflow; a tool class can be instantiated by multiple nodes.
- **Edges** represent data dependency: an edge from Node A to Node B means Node B references columns from Node A (via `ColumnRef`) or receives Node A's output DataFrame (via positional argument to a DataFrameTool).
- **`ColumnRef`** is created by subscripting a Node: `node["col"]`. It records the upstream node and column name. The engine validates column existence at construction time using `Node.get_output_schema()` (see §3.5), which covers both static `Outputs` and dynamic-but-resolvable schemas — `Generate(column_name="x")["x"]` validates immediately, and a fully-configured merge tool (e.g. `CrossJoin(Files(...), Generate(column_name="sensitivity", ...))`) validates the union of upstream column names. Validation is deferred to execution time only when the schema cannot be resolved (e.g. an upstream merge whose own upstream is unresolvable).
- The graph must remain a DAG.
  `Workflow.validate()` reports cycles, and planning/topological execution rejects them.
  Ordinary construction links new nodes to existing upstream nodes; editor mutation and loaded graphs must still use explicit validation before execution.
- **Source nodes** are simply nodes with no upstream data dependencies — they are not a separate tool type or code path. Both tool types can act as source nodes:
  - A **DataFrameTool** with no positional arguments receives an empty `dfs` list in `merge_dataframes` and produces the initial DataFrame (e.g., by listing files in a directory).
  - A **ProcessingTool** with no `ColumnRef` or `Node` arguments (only constants or defaults) is executed through the same code path as any other ProcessingTool. With no column bindings, a mapped tool uses one configuration invocation with index `["0"]`; a collective tool has no observations and receives constants/defaults through batch arguments. Both use the same admitted processing and result-association contract. This is useful when listing or loading files requires specialized libraries (e.g., reading HDF5 headers, DICOM metadata, OME-TIFF pyramids) that should not pollute the main process.

**Wire-format edge entries.** In `Workflow.to_dict() / from_dict()` every edge has an opaque stable `id` and one explicit variant.
A `column` edge carries `source_node`, `source_output`, `target_node`, and `target_input`.
A `dataframe` edge carries `source_node`, `target_node`, and exactly one of `target_position` or `target_input`.
The `id` round-trips unchanged and is copied onto matching `ValidationError` records; DataFrame positions are represented directly and require no sentinel field value.

### 4.3 The `Workflow` Object

`Workflow(storage_path=..., name="workflow", display_name=None, ...)` owns definition metadata, its immediate node map, one public interface, and root execution configuration.
`display_name` defaults to `name`.
Structural workflow and node names are non-empty and cannot contain `/`, which separates scoped execution paths.

All public materialization APIs require one concrete runtime storage root:

```python
Workflow(storage_path, ...)
Workflow.from_python(path_or_module, *, storage_path)
Workflow.from_dict(data, *, storage_path, ...)
Workflow.load(path, *, storage_path)
Workflow.import_archive(path, destination, *, storage_path)
```

`storage_path` always means the workflow's runtime root for cache records, provenance, run views, transient workspaces, and materialized outputs.
It is not an override, has no implicit fallback, and is never serialized into a graph or archive.
`Workflow.import_archive()` keeps the persistent extraction `destination` separate from runtime `storage_path`; the platform convention is to use `<destination>/results/`.
Persistent import requires an absent destination; an occupied directory, empty directory or symlink raises `FileExistsError` without overlaying its contents.
Complete entry and graph/archive-envelope admission precedes extraction into private sibling staging, which is published with native no-replace semantics before loading from the stable final root.
A publication collision preserves the winner; only owned unpublished staging is retired.
If loading fails after publication, the published definition remains available rather than being removed as if publication had never occurred.

Ordinary ad hoc graphs still register tools through the workflow context manager.
Reusable definitions additionally declare symbolic inputs and published outputs:

```python
workflow = Workflow(
    storage_path="./results",
    name="segment",
    display_name="Segment",
)
with workflow:
    image = workflow.input("image", ImagePath, id="input-image")
    masks = Segment()(input_image=image, name="segment")
    workflow.output("mask", masks["mask"], id="output-mask")
```

Calling this object in another active workflow returns `WorkflowNode`; root callers use `compute(inputs={...})`.
The `engine` preference is one of `direct`, `wetlands`, or `parsl` and is serialized as a string.
Live engines, Parsl Config/DFK objects, executor bindings, routes, task policy, credentials, and execution contexts are runtime-only and never enter graph or archive data.
An explicit engine passed to `compute()` or `compute_steps()` has precedence over the stored preference.
`to_dict()` emits the recursive graph.
`to_dict(include_custom_tools=True)` emits the portable archive envelope when custom sources exist.
`from_dict(data, storage_path=..., validate_only=True, partial=True)` retains its diagnostic tuple form and parses strict schema versions 1 and 2; version 1 normalizes to the canonical version-2 graph before subsequent identity operations.

### 4.4 Progress Monitoring

Workflows provide a callback-based progress mechanism for monitoring long-running executions:

```python
from bioimageflow import Workflow, ProgressEvent

def on_progress(event: ProgressEvent):
    print(f"[{event.node_name}] {event.status} — row {event.row}/{event.total_rows}")

workflow = Workflow(storage_path="./results", on_progress=on_progress)
# ... build graph ...
results.compute()
```

`ProgressEvent` reports:

| Field         | Type            | Description                                            |
|--------------|-----------------|--------------------------------------------------------|
| `node_name`   | `str`           | Name of the node being executed                        |
| `status`      | `str`           | One of: `"started"`, `"row_progress"`, `"row_complete"`, `"completed"`, `"cached"`, `"failed"`, `"cancelled"` |
| `result_key`  | `str \| None`   | V1 result key when the event is tied to a cacheable node result |
| `record_id`   | `str \| None`   | Selected record ID for `"completed"` and `"cached"` events |
| `row`         | `int`           | Current row index (for `row_complete` and `row_progress`) |
| `total_rows`  | `int`           | Total number of rows for this node                     |
| `message`     | `str \| None`   | Sub-row progress message from `RemoteTaskHandle.update()` |
| `current`     | `int \| None`   | Sub-row progress current value                         |
| `maximum`     | `int \| None`   | Sub-row progress maximum value                         |
| `timestamp`   | `float`         | Unix timestamp                                         |
| `diagnostic`  | `NodeFailureDiagnostic \| None` | Structured, sanitized failed-node diagnostic available to attached callbacks. |

`result_key` and `record_id` are cache identities only.
Diagnostic signatures are separate debug values and are not cache identities.
For a cache miss, `"started"` may include `result_key` while `record_id` remains `None` until the result is published and selected.
For non-reusable execution, both identities remain `None`.
Row/chunk `row_complete` events are emitted once per row in aligned position order even when worker futures finish out of order; whole-node batch emits no row-complete events.
**Accepted target — S09:** Observational callback failure must not select a scientific outcome or mask its primary error.
An independently observed owner cancellation/interruption follows the drain contract; exception type alone cannot universally distinguish that event from an exception raised inside a callback.

Progress events are immutable snapshots, delivered to optional best-effort observers outside scheduler locks.
Concurrent nodes may invoke `on_progress` concurrently; the observer is responsible for its own thread safety.
Observer failures are recorded as detached `progress-observer` cleanup diagnostics without selecting the scientific outcome or creating a pending persistence action.

### 4.5 Environment Configuration

`Workflow.get_environment()` provides access to per-environment launch configuration. It accepts a tool instance, an `EnvironmentSpec`, or an environment name string.
This configuration is Wetlands-only.
Parsl uses executor bindings and rejects `max_workers` or `worker_timeout` as Parsl routing or capacity settings.
Wetlands supports `max_workers` and `worker_timeout`.

```python
wf = Workflow(storage_path="./results", max_workers=4)

segmenter = CellposeSegmenter()
wf.get_environment(segmenter).max_workers = 2
```

Multiple calls with tools sharing the same environment return the same `WorkflowEnvironment` object. Configuration set via one tool applies to all tools in that environment.

**`WorkflowEnvironment`:**

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `name` | `str` | — | Environment name (read-only) |
| `spec` | `EnvironmentSpec` | — | The environment specification (read-only) |
| `max_workers` | `int` | `0` | Number of worker processes. `0` = use `Workflow.max_workers`. |
| `worker_timeout` | `float \| None` | `None` | Inactivity timeout in seconds. When set, Wetlands' health monitor marks the active task as `FAILED` and replaces the worker if it sends no IPC message within this duration — useful for catching native-code deadlocks or segfaults that don't close the pipe. The engine adds its own safety timeout of `max(worker_timeout * 1.5, worker_timeout + 60)` to `task.wait_for()`; if that fires, `WorkerTimeoutError` is raised. `None` = no timeout. |

#### 4.5.1 Resource Lifetime and Ownership

The public `ResourceLifetime` string enum and `resource_lifetime` parameter define engine resource ownership:

| Value | Execution completion, failure, or cancellation | `engine.close()` | Ownership |
|-------|-------------------------------------------------|------------------|-----------|
| `"execution"` | Drains work and cleans engine-created resources. | Idempotent cleanup. | One execution. |
| `"engine"` | Drains work and retains engine-created resources. | Drains active work and cleans owned resources. | Engine session. |
| `"external"` | Drains only work submitted by this engine and leaves injected resources running. | Leaves caller resources running. | Caller. |

Direct execution accepts only the default no-resource `"execution"` policy.
Wetlands applies the policy to `WetlandsEnvManager` ownership.
Parsl applies it to DFK and executor ownership.
An injected Wetlands manager or Parsl DFK requires `"external"`, and `"external"` requires the corresponding injected resource.

Every engine exposes idempotent `close()`, `__enter__`, and `__exit__`; executing a closed engine raises `RuntimeError`.
**Accepted target — S09:** Idempotency does not excuse a failed physical close: retain cleanup ownership and grants for retry, report pending/error honestly, and release no caller-owned engine or manager.
Task outcome and cessation of task writers, public operation completion, and physical pool retirement are distinct fences.
One execution reservation releases once on every setup, success, failure, cancellation and iterator-close exit; setup refusal leaves no running binding or view claim.
Run-view setup records exclusive directory ownership before its first metadata write; failure terminalizes or cleans only that admitted directory with the same captured filesystem identity, never a preexisting run view.
A refused start with a newly admitted context binding but no allocated view fails that context without manufacturing run metadata.
Rejected reuse preserves every prior context status, callback and run view.
Context-binding admission and run-directory ownership are independent authorities.
Closing or exhausting a steps generator applies its cleanup policy after submitted work drains.

`Workflow.create_engine()` is the only engine factory:

```python
workflow.create_engine(
    *,
    resource_lifetime="execution",
    env_manager=None,
    parsl_config=None,
    dfk=None,
    executor_bindings=None,
    parsl_node_routes=None,
    parsl_environment_routes=None,
    parsl_shared_runtime_root=None,
    parsl_execution="workflow",
    parsl_task_policy=None,
)
```

Direct rejects `env_manager`, non-default lifetime values, and every Parsl argument.
Wetlands accepts its manager and lifetime arguments and rejects every Parsl argument.
Parsl rejects `env_manager`, requires bindings and exactly one of Config or DFK, and forwards only Parsl runtime values.
Bare `Workflow(storage_path="./results", engine="parsl").compute(...)` has no implicit cluster configuration and fails before graph execution with an explicit `ParslEngine` construction example.

`WetlandsEnvManager` provides these public, thread-safe lifecycle methods:

- `stop(env_name) -> bool` returns `True` only after successful selected retirement, and `False` when absent or an ordinary close/retirement failure leaves its owner retained for retry; it is not a running-status probe.
- `is_running(env_name) -> bool` reports whether the adapter tracks that name as launched.
- `running_environments() -> tuple[str, ...]` returns sorted tracked environment names.
- `shutdown_all() -> None` strictly attempts every captured pool, raises `EnvironmentShutdownError` with original ordinary close or grant-retirement failures, and retries only retained pools on a later call.

Manager status is lifecycle introspection, not a worker health probe.
Applications must not inspect or mutate `_envs` or `_launch_configs`.

A retained worker process preserves imported libraries, CUDA process state, module registries, and the cached `ProcessingTool` instance.
It does not cache objects that tool code reconstructs inside `process_row` or `process_batch`.
The first-party `Cellpose3`, `CellposeSAM`, and `StarDistSegmenter` tools therefore lazily cache one model on their worker-side tool instance.
Cellpose3 caches by `model_type`, CellposeSAM caches by `pretrained_model`, and StarDist caches by `model_name`.
Inference-only arguments such as Cellpose sampling, thresholds, normalization, and flow smoothing are evaluated per row without invalidating the cached model.
Changing the model key replaces the single cached reference, while `clear_model_cache()` provides explicit invalidation without accumulating an unbounded set of GPU models.
`clear_model_cache()` affects the tool instance in the current process; an orchestrator application invalidates remote worker caches by stopping that environment through `WetlandsEnvManager.stop()` or by closing its owning engine.
Other heavy tools remain responsible for applying the same pattern to objects they construct inside their processing methods.

#### 4.5.2 Parsl Engine Configuration

Parsl is installed through the bounded `bioimageflow[parsl]` extra.
Ordinary package import, non-Parsl workflow construction, serialization, validation, planning, and import of public Parsl value types do not import the external Parsl package.
The package is loaded only when a Parsl operation requires it.

The canonical attached API is:

```python
engine = ParslEngine(
    parsl_config=config,
    executor_bindings=bindings,
    resource_lifetime="engine",
)

with engine:
    result = workflow.compute(inputs=inputs, engine=engine)
```

`ParslEngine` accepts exactly one of `parsl_config` and `dfk`, required executor bindings, optional scoped-node and environment-identity routes, an optional absolute shared runtime root, `execution="workflow" | "parallel" | "sequential"`, `storage_mode="shared_fs"`, an optional `ParslTaskPolicy`, and `resource_lifetime`.
An injected DFK requires `resource_lifetime="external"`.
`storage_mode="staged"` is recognized and rejected until a separate staging contract exists.

`ParslTaskPolicy`, `WorkerSlotCapacity`, `ExecutorCapabilities`, `WorkerEnvironmentAttestation`, and `ExecutorBinding` are strict immutable JSON-safe values.
`ParslTaskPolicy(row_chunk_size=1, max_in_flight=32)` requires two positive integers.
`row_chunk_size` groups consecutive row positions into one task, while `max_in_flight` bounds all unfinished Parsl futures and may be lowered for a node by `ResourceSpec.max_concurrent`.
Whole-node `process_batch()` remains one task regardless of `row_chunk_size`.
Parsl Config must use `retries=0` because BioImageFlow owns deterministic task failure selection and rejects opaque Parsl retries.
Live Config, DFK, executor/provider objects, routes, credentials, and secrets remain runtime-only.
`ParslTaskError` is the public structured remote-error subtype.

#### 4.5.3 Submitted Parsl Execution

`submit_workflow()` is the public separate-process launcher above `ParslEngine`.
It allocates a run ID and complete control directory before starting or describing an orchestrator:

```python
run = submit_workflow(
    workflow,
    inputs=inputs,
    parsl_config=ParslConfigRef(
        "my_application.parsl_config:build_config",
        {"queue": "analysis"},
        secret_refs={"credential": "BIF_CLUSTER_CREDENTIAL"},
    ),
    executor_bindings=bindings,
    node_routes=node_routes,
    environment_routes=environment_routes,
    shared_runtime_root=shared_runtime_root,
    task_policy=ParslTaskPolicy(),
    launch=OrchestratorLaunchConfig(backend="local"),
)
```

`ParslConfigRef.factory` is an importable `module:callable` configuration factory.
Its keyword arguments are finite JSON-safe values and its optional secret references are opaque environment-variable names resolved by the orchestrator host.
Literal credentials must not be supplied, secret-looking field names are rejected, and arbitrary callables, pickle payloads, Config, DFK, executor, and provider objects are rejected.

The submitted workflow definition is exactly the canonical recursive graph-v2 payload or archive-v2 envelope.
The shared local definition boundary uses the one current strict graph/archive grammar before submission identity is computed; distributed implementation conformance is excluded from S/T/C.
Runtime storage stays outside that definition: `workflow.storage_path` is normalized into launcher metadata and passed explicitly to `Workflow.from_dict(..., storage_path=...)` in the detached process.
Partial workflows, unresolved tools, invalid routes, unsupported launch backends, and unavailable secret references fail before allocation or process launch as applicable.

The invocation is either the root interface with serialized `inputs`, or ordered immediate node names in `targets`.
The two forms are mutually exclusive.
Typed constants preserve Python scalar, collection, and absolute Path values without pickle.
Root DataFrames are stored under the control directory and verified by transport and canonical logical digests before DFK acquisition.

`OrchestratorLaunchConfig(backend="local")` starts a separate Python process.
`backend="manual"` writes a reproducible shell-free command descriptor and remains prepared until that command is executed.
`PSIJLaunchConfig` submits exactly one Slurm, PBS, or LSF scheduler job for the orchestrator.
The cluster environment must contain `bioimageflow[parsl,psij]`, the selected site PSI/J executor plugin, the importable Parsl configuration factory, and every tool environment required by its workers.
It requires an explicit positive walltime and supports strict queue, project/account, core-count, absolute cluster work-directory, and hard-cancel values without native scheduler directives, environment strings, or live PSI/J objects.
An optional `PreLaunchScript` is supplied to `submit_workflow()` or `prepare_remote_submission()` separately from the JSON-safe `PSIJLaunchConfig`.
`from_text()` and `from_local_file()` are uploaded and digest-bound during local preparation; `from_cluster_file()` names a normalized absolute cluster path and may include an expected SHA-256 digest.
The cluster agent securely snapshots a cluster file before launcher allocation, rejects a supplied digest mismatch, and installs every source kind as the same read-only run-owned `bootstrap/psij-pre-launch.sh` artifact.
The immutable PSI/J intent binds that artifact's confined absolute path, size, and observed digest, and `JobSpec.pre_launch` never receives the original mutable source path.
The supported PSI/J launcher sources the script once on the scheduler job's service node before the orchestrator executable; exports and directory changes affect the orchestrator, while Parsl worker initialization remains the provider configuration's responsibility.
Direct scheduler backend aliases and OAR are not supported.
The PSI/J launcher persists immutable submit intent before external submission and a correlated native-job receipt immediately afterward.
An intent without a receipt is never automatically resubmitted; it remains prepared with stable uncertain-submission metadata until explicitly cancelled.
Receipt-backed clients reconstruct the same executor and fixed shared PSI/J work directory to observe or cancel the exact native job after restart.
Launcher backends start only the orchestrator; Parsl providers allocate workers.

`WorkflowRun.open(storage_path, run_id)` reconnects without process-local state.
Its `status`, `refresh()`, `progress()`, `logs()`, `cancel()`, `plan_retry()`, `start_retry()`, `load_result()`, and `export_result()` methods read durable launcher artifacts.
`logs()` returns the stdout and stderr bytes currently persisted in the launcher log files.
Terminal workflow status does not imply that the detached orchestrator process has exited or flushed all buffered output; producers must flush any output required to be visible before a later status transition.
Every submitted run uses `bioimageflow.launcher.submission.v1` with nullable `retry_plan`, and every bounded remote observation uses the single fixed `bioimageflow.launcher.run-observation.v1` shape with the same nullable provenance.
Status uses `prepared`, `starting`, `running`, `finalizing`, `cancel_requested`, `succeeded`, `failed`, `cancelled`, and `lost`.
Every state mutation is a guarded revision and claim-epoch compare-and-swap.

Only terminal `succeeded`, `failed`, `cancelled`, and `lost` submitted runs are retryable.
`plan_retry()` creates no run or resource allocation and mutates no cache pointer.
Its strict `bioimageflow.run_retry_plan.v1` binds the canonical storage path, parent status revision, retained submission digest, retained `inputs/` and `bootstrap/` material digest and entry count, cache-selection revision, optional scoped `RecomputeRequest`, exact selected current pointers, active-run conflicts, deterministic child run ID, and canonical plan digest.
The plan contains no resolved secret and round-trips through `to_dict()` and `from_dict()`.
`start_retry(plan)` is the idempotent restart-safe public confirmation boundary for local and remote handles.
Under the shared allocation guard it revalidates all bindings, refuses active attached or submitted executions, atomically allocates the child submission, and journals resumable removal of the exact current pointers before invoking the retained launch configuration.
The child-owned `bioimageflow.launcher.retry-transaction.v1` records `validated`, `invalidated`, `dispatched`, or `uncertain`; replay finishes partial pointer moves, cleans hidden backups on a best-effort basis after durable invalidation, dispatches only when no backend attempt marker exists, and never automatically repeats an uncertain submission.
The child clones the exact retained graph, invocation, targets, node overrides, and custom sources, copies run-owned input and bootstrap content, and reuses verified content-addressed uploads without reading original laptop paths.
It exposes the full retry plan and parent ID after reconnect.
Ordinary retry leaves current selections intact; recompute invalidates selected current pointers and optionally transitive downstream selections but never deletes immutable records.
Uncertain scheduler submission consumes the prepared object and never triggers automatic resubmission; recovery reconnects to the plan's child run ID.

Cancellation of an active run commits durable `cancel_requested` state before signaling the workflow.
Successful return installation and cancellation race through the guarded `running -> finalizing` transition: cancellation wins before that transition, while finalizing is non-cancellable.
An optional local or PSI/J hard-cancellation grace may terminate the exact orchestrator process or scheduler job through a reconnected run handle; confirmed termination records `lost` because provider and writer cleanup cannot be proven.

A successful submitted run persists its exact public DataFrame or ordered mapping beneath `launcher/v1/runs/<run-id>/return/` before canonical and launcher success.
Record-backed path cells address exact immutable record IDs, external paths remain typed external references, and transient owned assets are copied into the return.
Historical result loading never consults `current.json`.

`WorkflowRun.export_result(destination)` and `RemoteWorkflowRun.export_result(destination)` build or download the same immutable verified result bundle through a private sibling and atomic destination installation.
`WorkflowRun.load_result()` reads the local retained return without exporting it.
An existing destination is idempotent only when its full expected bundle digest, run ID, storage binding, manifest, and entry digests match.
Local result installation and reuse validate the storage binding as an absolute canonical native path, including Windows drive and extended-length paths. Remote result downloads retain absolute canonical POSIX storage bindings; both paths retain full digest, run identity and entry verification.
All export failures derive from `WorkflowResultExportError`; destination conflicts raise `WorkflowResultDestinationError`, bundle verification raises `WorkflowResultIntegrityError`, actual SSH/SFTP failures raise `SSHTransportError`, and unavailable retained assets raise `WorkflowRunResultUnavailableError`.
`WorkflowExecutionContext.export_result(value, destination=...)` creates the same bundle for a successful attached Direct, Wetlands, or Parsl run from engine-neutral provider outcomes.
Attached root exports preserve published output names while resolving exact provider addresses without the synthetic execution-root prefix; genuine nested workflow names remain part of those addresses.
Attached export snapshots the caller-supplied successful value at export time and must occur before caller mutation or transient-asset removal; a repeated export to the installed destination uses its retained expected digest.
`WorkflowExecutionContext.export_result_bundle(value, destination=...)` returns the installed absolute `Path` without allocating hydrated arrays or result groups.
It shares the materialized attached export's successful binding, exact provider routes, context identity lock, retained digest, full bundle verification, transactional installation and error contract; either API can subsequently verify and reuse the same installed destination.

Laptop-to-cluster submission uses the system OpenSSH and SFTP clients plus the installed one-shot `bioimageflow-cluster-agent`.
`SSHSubmissionTransport` carries only a host alias or `user@host`, normalized absolute cluster staging root, safe absolute remote executable, and finite timeout.
OpenSSH retains normal user configuration, agent authentication, `ProxyJump`, and host-key verification; BioImageFlow supplies no credentials, arbitrary SSH options, inline SSH shell fragments, or host-key bypass.

Only a path value explicitly wrapped in `LocalUpload(Path(...))` reads laptop bytes.
`LocalUpload` is accepted as a path-like root input, recursively at path-shaped leaves inside root lists or tuples, and through invocation-only `node_input_overrides` keyed by scoped tool-node path and input name.
Ordinary `Path` values remain explicit normalized absolute cluster paths without laptop filesystem probing, and path-looking strings remain strings.
Root DataFrames use the existing logical/Parquet transport, reject `LocalUpload` cells and relative typed `Path` cells, and preserve string cells.

`inspect_remote_node_paths(workflow)` recursively returns a JSON-safe `bioimageflow.remote_node_path_plan.v1` without reading local files, contacting the cluster, creating a run, or allocating resources.
Each record contains the scoped node path, input name, path/list/tuple shape, nullability, path-picker hint, current path spellings, and whether those spellings are valid normalized cluster paths.
Connected fields, workflow boundary nodes, and non-path inputs are not overridable node data sources.

`node_input_overrides={"scope/node": {"field": value}}` exists only on transported `submit_workflow()` and `prepare_remote_submission()` calls.
Values recursively contain only `Path`, `LocalUpload`, `None`, list, or tuple according to the declared input annotation.
The laptop validates every target before reading selected uploads, snapshots upload bytes into the immutable bundle, and never serializes original laptop source paths.
The cluster agent independently verifies each uploaded tree and target, resolves uploaded values to content-addressed installed paths, applies them to a fresh reconstructed workflow, and submits the effective graph without mutating the caller's workflow.
Unknown, duplicate, connected, workflow-boundary, non-path, type-incompatible, and relative unmarked override values are rejected before launcher allocation or scheduler submission.

Workflow graph constants recursively and losslessly encode `Path`, list, tuple, and dictionary values.
This includes explicit path collections such as `Files(files=[Path(...), Path(...)])`; unsupported constants are rejected rather than silently stringified.
`PreLaunchScript.from_text()` and `from_local_file()` are the other explicit laptop-byte boundaries.
They accept non-empty UTF-8 content up to 64 KiB, reject NUL bytes, symlinks, special files, and concurrent source mutation, preserve bytes without newline normalization, and exclude content and local source paths from representations and serialized metadata.
`PreLaunchScript.from_cluster_file()` does not probe the laptop; prepared manifests expose its path and optional expected digest as an external source because its observed bytes are not known until submission.
Without an expected digest, confirmation binds the cluster path but not its pre-submission content; the observed run digest remains durable provenance.
The workflow's existing absolute cluster `storage_path` travels beside the graph/archive and remains the sole value passed to `Workflow.from_dict`.

The one-shot `bioimageflow.cluster.command.v1` protocol implements upload, submission, bounded observation, cancellation, and result preparation operations with exact JSON schemas and canonical UUID4 operation request IDs.
Operation receipts make equal retries idempotent and reject request-ID digest conflicts.
SFTP writes only beneath a server-issued partial upload path.
Commit verifies a complete canonical manifest, rejects unsafe or tampered trees, atomically marks the upload ready, and installs a read-only content-addressed object.
The staging root is disjoint from workflow storage and never changes launcher, cache, run-view, or output-view layouts.
Before launcher allocation, submit durably binds the request to one preallocated launcher run ID and then reuses the cluster-local Phase 1b allocation and PSI/J dispatch path.
Passing `transport=SSHSubmissionTransport(...)` to `submit_workflow()` requires `PSIJLaunchConfig` and returns `RemoteWorkflowRun`; omitting transport preserves the existing local `WorkflowRun` behavior and type.
`RemoteWorkflowRun.open(transport, storage_path, run_id)` reconnects without local control/view path claims and validates the cluster storage/run binding before exposing state.
Refresh delegates to the cluster-local `WorkflowRun.refresh()`, wait uses interruptible client polling with monotonic deadlines, and progress retains the server's global sequences.
`RemoteWorkflowRun.logs()` uses bounded internal pages, byte offsets, file identities, and truncation detection to assemble complete current stdout and stderr snapshots before replacement decoding.
Each call returns the complete currently available combined text; no byte cursor is exposed in the public API.
Cancellation is a receipt-backed retry-safe delegation to cluster-local `WorkflowRun.cancel()`.

Successful remote results are prepared as immutable content-addressed transport objects after validating the exact Phase 1b return.
The object contains exact Parquet frames, self-contained return assets, and only the immutable record assets named by typed return locators; it never consults `current.json` or copies launcher state, cache records, run views, or output views.
The laptop downloads into a unique sibling candidate, validates the final manifest, paths, file types, sizes, and SHA-256 digests, and atomically installs the requested destination.
Every component of the destination's parent path must already be a real directory and not a symlink.
An existing destination is accepted only when it is the exact verified bundle for the same run.
Only record-owned and return-owned cells are rebound to verified laptop-local assets; declared external cluster Paths remain cluster Paths, and SharedArray values receive fresh laptop-local backing.

### 4.6 Input Binding Logic (Graph Construction)

At graph construction time, the engine builds an **input binding plan** for each tool call. The binding rules differ by tool type, reflecting their different relationships with upstream data.

#### ProcessingTool Binding

All inputs are keyword arguments. Each must be one of:

1. **Column Reference (`node["col"]`):** Binds the input field to a specific column from a specific upstream node. Creates a dependency edge. The engine validates column existence and type compatibility (per [Section 2.4](#24-type-compatibility)) at construction time for upstream nodes with known output schemas (i.e., nodes whose tool declares `Outputs`). For DataFrameTool upstream nodes without `Outputs`, column validation is deferred to execution time.
2. **Node Shorthand (`node`):** Equivalent to `node["field_name"]` where `field_name` is the keyword argument name. Raises `ColumnNotFoundError` if the upstream node has no column with that name.
3. **Constant Value:** A literal value (not a Node or ColumnRef), retained for all rows.
   `Workflow.validate()` checks supplied constants against the `Inputs` field type using Pydantic; construction retains invalid editor values so diagnostics can be collected explicitly.
4. **Default Value:** If the `Inputs` field has a default and no argument was provided, use the default.
5. **Failure:** If no source is found for a required field, raise `BindingError` listing the missing field and available sources.

#### DataFrameTool Binding

Positional arguments are upstream nodes — their output DataFrames are passed to `merge_dataframes`. Keyword arguments are `Inputs` parameters (constants only, not column references).
Both `ColumnRef` values and node shorthand in these keyword arguments raise `BindingError` during ordinary construction and produce structured validation errors under error capture or portable graph loading.
Recursive interface bindings obey the same constraint at their ultimate tool target, with scoped node, input field, and edge identity retained in diagnostics when available.

Construction checks keyword names and binding kinds against the tool's `Inputs` declaration.
Explicit workflow validation checks constant parameter types using Pydantic, while runtime resolution checks supplied workflow input values and resolved bindings as appropriate.

#### No Auto-Resolution

There is no implicit name-based or type-based column matching. Every column binding is explicit — the developer specifies exactly which column from which upstream node feeds each input field. This eliminates fragility from upstream schema changes and makes every data flow visible in the code.

#### Error Collection

When `Node.__init__` runs under `Workflow.capture_errors()`, `BindingError` / `ColumnNotFoundError` raised by the binding rules above are appended to the active capture buffer as `ValidationError` entries instead of raising, and the node is registered with best-effort partial bindings so subsequent nodes can still be wired. See [Section 4.3](#43-the-workflow-object) for the `capture_errors()` contract and the Validation Error Reference section for the `ValidationError` shape.

### 4.6a Enabling and Disabling Nodes

Nodes can be temporarily disabled so the engine skips them during execution. This is designed for GUI workflows where users want to iterate on part of a pipeline without executing expensive downstream nodes.

#### Node-Level API

Each node has an `enabled` attribute (default: `True`) and convenience methods:

```python
masks = segment(input_image=raw["path"])
masks.enabled          # True (default)
masks.disable()        # Sets enabled = False
masks.enable()         # Sets enabled = True
masks.enabled = False  # Direct assignment also works
```

#### Workflow-Level API

The Workflow provides `disable()` and `enable()` methods that accept node references or node names (strings). This is convenient for GUIs that know node names but may not hold Python references:

```python
wf.disable(masks)               # By reference
wf.disable("stub_segmenter_1")  # By name
wf.enable("stub_segmenter_1")   # Re-enable by name
wf.disable(masks, results)      # Multiple nodes at once
```

Passing an unknown name raises `KeyError`.

#### Execution Semantics

1. **Disabled nodes are not executed** — no cache lookup, no computation, no side effects.
2. **Implicit skip propagation** — any node whose upstream dependency chain includes a disabled node is also skipped (it cannot run without its inputs). This propagation is computed in O(V) after topological sort.
3. **Graph structure is preserved** — disabling a node does not alter edges, bindings, or registration. Re-enabling restores the original wiring.
4. **Caching is unaffected** — the `enabled` flag is not part of result-key material. Re-enabling a node with the same parameters and selected upstream records can hit the existing cache.
5. **Return value** — `compute()` returns results only for target nodes that were actually executed:
   - If all targets are disabled or have disabled upstreams, `DisabledNodeError` is raised.
   - If some targets are disabled in a multi-target call, only executed targets appear in the returned dict.

#### Step-by-Step Execution (`compute_steps`)

When using `compute_steps()`, skipped nodes are still yielded so the GUI can display them (e.g., grayed out). Each `NodeStep` exposes a `skipped` property:
`compute_steps()` remains a supported execution API and uses the same cache semantics as `compute()`: cache lookup uses result keys and selected `current.json` records, cache misses publish immutable records, and run views point at the selected records.

```python
for step in wf.compute_steps(results):
    if step.skipped:
        print(f"  [skipped] {step.node_name}")
        continue
    df = step.execute()
    print(f"  [done] {step.node_name}: {len(df)} rows")
```

Calling `execute()` on a skipped step raises `DisabledNodeError`.

#### Serialization

The `enabled` flag is persisted in the JSON export. When `enabled` is `False`, the node entry includes `"enabled": false`. Enabled nodes (the default) omit the key to keep the format clean:

```json
{
  "name": "segmenter_1",
  "type": "tool",
  "tool_module": "my_tools.segmenter",
  "tool_class": "Segmenter",
  "tool_package": "my_tools",
  "tool_package_version": "1.0.0",
  "constants": {"diameter": {"__type__": "float", "value": 30.0}},
  "enabled": false
}
```

`tool_module` stores the **canonical** module path (not the scoped `__1_0_0` variant). When `tool_package` and `tool_package_version` are present, `Workflow.load()` uses `load_versioned_package()` to load the package and `resolve_tool_class()` to find the class in the scoped namespace. Workflows should include package identity for package tools.

`Workflow.load(path, storage_path=...)` restores the flag: disabled nodes remain disabled in the loaded workflow.

### 4.7 WorkflowSession (Incremental Editing API)

See §4.6 for ordinary versus diagnostic admission; session caching is an optimization and must not retain stale validation after meaning changes.

`WorkflowSession` is a **dict-backed** editing API for clients that choose to edit the library's portable graph format incrementally.
**Accepted target — S02:** The session dictionary is its one edit authority; a materialized Workflow is a derived projection.
Ordinary mutation either publishes a coherent change or leaves prior node, edge, interface and name ownership unchanged; explicit diagnostic editing may retain incomplete values with current scoped errors.
Validation and planning facts follow meaning changes, including constants, defaults and enabled state, rather than only an edit's structural label.
Its dictionary owns editable state within that session; a `Workflow` is materialized on demand and may be reused only while its derived definition, schema and diagnostics remain current.
It does not prescribe host persistence, draft ownership, or revision protocols.
The BioImageFlow platform instead owns its canonical recursive `GraphState`, saved envelopes, and revisioned root drafts/nested snapshots, translating accepted graphs into library objects in memory.

Both session constructors require the same runtime root and keep it outside the wire-format dictionary:

```python
WorkflowSession(data=None, *, storage_path, registry=None)
WorkflowSession.from_dict(data, *, storage_path, registry=None)
```

```python
from bioimageflow import WorkflowSession

results = workflow_directory / "results"
s = WorkflowSession(data, storage_path=results)
s = WorkflowSession.from_dict(data, storage_path=results)

# Mutations
s.add_node({"name": "load", "type": "tool", "tool_module": "...",
            "tool_class": "...", "tool_package": None,
            "tool_package_version": None, "constants": {...}})
s.remove_node("load")                  # also strips edges that touch it
s.add_edge({"type": "column", "id": "e1", "source_node": "load",
            "source_output": "path", "target_node": "seg",
            "target_input": "input_image"})
s.remove_edge("e1")                    # by edge id
s.set_constant("seg", "diameter", 30.0)
s.set_enabled("seg", False)

# Read-only views (deep copies)
s.nodes        # dict[str, dict] keyed by node name
s.edges        # list[dict]
s.errors       # list[ValidationError] from the last validate() (or empty)
s.failed_nodes # dict[str, ValidationError] from the last to_workflow() build

# Materialization
data = s.to_dict()                     # snapshot of the wire format
wf = s.to_workflow()                   # materialized projection, not edit authority
errs = s.validate()                    # current meaning must govern diagnostics
plan = s.plan()                        # refreshes storage-facing cache state
```

**Edit semantics.** Every edit constructs an owned candidate current graph and admits its structural endpoints, values and declaration bindings before replacing the session authority.
`set_constant` removes the competing incoming edge for that exact field in the same candidate; removing a node also removes its interface sources/targets and inputs with no surviving targets.
A refused edit leaves the previous graph and materialization unchanged.
Accepted edits, including constants and enabled flags, replace the derived materialization rather than mutating a previously returned Workflow in place.
A later session storage-root assignment invalidates its materialization; previously returned definitions retain their prior runtime root.
Validation facts belong only to the current session revision, while incomplete diagnostic graphs expose current scoped errors and cannot execute.

`to_workflow()` always uses `Workflow.from_dict(storage_path=s.storage_path, validate_only=True, partial=True, auto_install=False)`, so per-node failures surface in `wf.failed_nodes` rather than raising. Callers should treat `s.failed_nodes` and `s.is_partial` (via the cached workflow) as part of normal operation, not as exceptional state.

`WorkflowSession.plan()` does not reuse a stale storage snapshot.
It may reuse the materialized workflow object, but every call refreshes storage-facing cache state before planning.
This guarantees that cache status reflects the session's current `storage_path`, node enabled state, constants, graph structure, and external `current.json` changes even when the workflow object was materialized earlier.

**Round-trip identity.** `WorkflowSession(data, storage_path=results).to_dict()` preserves the wire format including edge `id` keys, constant envelopes, and the `enabled` flag (the latter is omitted when re-enabling, matching `Workflow.to_dict`'s clean form).
The session storage path remains runtime-only and is absent from the returned dictionary.

---

## 5. Execution

### 5.1 The Serialization Boundary

The system has an orchestrator context and optional isolated processing workers.
`ProcessingTool` spans the boundary for Wetlands and Parsl; direct execution calls the same tool contract locally.
`DataFrameTool` runs entirely in the orchestrator.
Its merge boundary receives execution-owned working inputs preserving each positional provider table's actual index labels and cardinality.
The engine passes those operands to the chosen merge method without first expanding coarser rows to finer descendant indexes.
For example, root rows `0=A, 1=B` and a related filtered branch `0::0=I, 0::1=J` give `CrossJoin` exactly `A/I, A/J, B/I, B/J`; the default literal index inner join has no matching rows.
Example `ParameterSweepResults` and `DeconvolutionMetrics` pair subordinate tables by unique actual index keys, preserving the first table's order and labels.
Missing, extra or duplicate keys refuse before metrics or image reads; parameter-sweep mosaic aggregation and scientific formulas retain their declared behavior.

| Aspect          | Orchestrator (Main Process)                            | Isolated Processing Worker                             |
|----------------|--------------------------------------------------------|--------------------------------------------------------|
| **Role**        | Planning, scheduling, data management, DataFrameTool execution | Executing ProcessingTool logic                         |
| **Packages**    | `bioimageflow` + `bioimageflow-core` + Pandas + Pydantic + graph lib | `bioimageflow-core` + NumPy + tool dependencies        |
| **State**       | Holds the DataFrame, graph, cache                      | Runtime state allowed (e.g., cached model instances)   |
| **Data in/out** | Strict worker-safe task/result dictionaries            | Strict worker-safe task/result dictionaries            |

**Worker lifecycle contract:**
- State set on `self` during graph construction is not available in the worker.
- Worker-local runtime state is allowed and recommended for expensive resources (e.g., loaded GPU models cached in instance dictionaries).
- `process_row` / `process_batch` must be deterministic for the same `Arguments` and declared tool/runtime configuration.

### 5.2 Execution Lifecycle

When `node.compute()` is called:

1. **Graph Traversal:** Topological sort resolves requested data dependencies. Recursive workflow invocation also completes its enabled internal terminals (§14), including detached completion-only branches, without adding those branches to unrelated scientific identity.

1b. **Disabled-Node Filtering:** After topological sort, the engine walks the ordered list and removes disabled nodes and any node whose upstream includes a disabled node (see [Section 4.6a](#46a-enabling-and-disabling-nodes)). This is O(V) since upstreams are already classified by the time each node is visited.

2. **Per-Node Execution** (in topological order, skipping filtered nodes). The engine dispatches to different paths depending on the tool type:

#### DataFrameTool Execution Path

   1. **Collect Upstream DataFrames:** Gather the output DataFrames from all positional upstream nodes.
   2. **Resolve Arguments:** Resolve `Inputs` parameters into a single `Arguments` object (all constants, validated via Pydantic). Path-typed values are converted to absolute runtime paths before `merge_dataframes()` or `transform()` is called.
   3. **Cache Check:** Resolve the optional reusable result key from node identity, resolved arguments, tool/environment identity, root DataFrame logical digests, and selected upstream provider/selector record references. If the key exists and `current.json` selects a valid reusable record, load that exact selected record and refresh its derived run view without publishing another record.
   4. **Working Inputs and Merge:** Before calling a DataFrame tool hook, capture execution-owned mutable working DataFrames from the selected provider frames. Call `tool.merge_dataframes(dfs, arguments)` on those working inputs; the default inner join reuses its single working input without another ownership copy. A custom merge may return and mutate a working input without changing a selected provider frame or sibling consumer. Supported native numeric cells are detached; sealed SharedArray descriptors retain their admitted physical identity and leases. This boundary does not deepcopy arbitrary Python objects.
   5. **Transform:** Call `tool.transform(df, arguments)`. Returns a (potentially different) DataFrame. Default: identity (passthrough).
   6. **Caching:** When reusable, publish the result as an immutable cache record under `storage_path/cache/v1/` and update the run view from the selected record. When identity is unavailable, return the in-memory DataFrame without creating cache or view artifacts.

#### ProcessingTool Execution Path

   1. **Index Alignment:** Collect all upstream nodes referenced via column bindings. Compute the aligned index — the finest-grained index that is compatible with all upstream indices (see [Section 5.3](#53-dataframe-semantics)). If upstream indices are incompatible (no common lineage), raise `IndexAlignmentError`.
   2. **Value Resolution:** For each row in the aligned index, materialize input values from the column bindings. The orchestrator validates resolved values using Pydantic models built from the tool's `IOModel` declarations. Path-typed values are converted to absolute runtime paths in the orchestrator.
   3. **Output Templating:** Resolve output path templates for every row (see [Section 7.1](#71-output-templating-engine)). The owner planner checks one destination per file group and no shared destination across different owners before the affected scientific callback or worker submission, independently of the writer library. Ordinary admitted Workflow Processing resolves paths beneath the selected reusable-attempt `assets/` directory.
   4. **Cache Check:** Resolve the concrete scientific key from node identity, resolved arguments, admitted tool/environment identity, and pinned provider/selector record references. A valid selected record is loaded immediately. An unavailable upstream selection is an invariant error before scientific dispatch or workspace acquisition, not a silent non-reusable Processing fallback.
   5. **Execution Context:** Allocate a required invocation ID and use `cache/v1/results/<result-shard>/<result-key>/attempts/<attempt-id>/staging/`. Build one `ExecutionContext` per input row and one batch context with shared `assets/`, `work/`, and `rows/` roots plus private row/batch directories. Public Storage transient workspaces remain a separate explicit caller contract.
   6. **Serialization:** Encode each worker-boundary call as strict `ProcessingTask`. Every task has a task ID and invocation ID; `cache_attempt_id` is present only for reusable execution.
   7. **Backend Preparation:** Direct acquires no remote resource. Wetlands prepares the selected environment. Parsl completes route validation, archive materialization, DFK acquisition, and executor preflight before processing submission.
   8. **Dispatch:** If `process_batch` was overridden, call one whole-node batch operation. Otherwise, dispatch row calls or explicit row chunks. Wetlands and Parsl use the same core protocol, origin resolver, worker entry point, and worker-instance cache. Parsl submission is bounded and results are collected by aligned position rather than completion order.
   8b. **Output Validation:** The shared orchestrator validator reconstructs returned dictionaries in declared field order, rejects missing/extra fields and invalid types or paths, normalizes mapped row and mapped batch returns to per-input output groups and collective batch returns to one flat output list, and enforces correlated ordered groups for the admitted batch contract.
   **Accepted target — S06:** Mapped per-row returns retain exact input-position correspondence; collective results retain explicit association to all consumed inputs and aggregate lineage, including configured empty-input artifacts.
   The current all-consumed output-group contract applies to collective dispatch; no forced aggregate duplication or main-process relocation is permitted.
   9. **DataFrame Construction:** Build the output DataFrame from the tool's results. The output contains **only** the columns declared in `Outputs` (no upstream columns are carried forward). Mapped outputs preserve the aligned input index, with explosion for 1-to-N outputs (see Section 5.3). Collective aggregates use one group containing the ordered actual consumed rows and a separate node/result-key-qualified aggregate output domain, including an empty consumed association. This DataFrame is the node's graph-level output and may be passed as a positional upstream input to a `DataFrameTool`; individual declared columns remain addressable through `ColumnRef` bindings. If a tool writes a resolved declared template output but returns zero dataframe rows, the dataframe remains empty; the asset is published through the record manifest, not by adding a sentinel row. If a table-only tool declares `zero_row_scalar_outputs`, each input row that returns zero dataframe rows publishes those scalar values as manifest-only `scalar_output` metadata; the values are included in record identity and run views but are not rehydrated into dataframe rows.
   10. **Caching:** Ordinary admitted Processing publishes the canonical logical dataframe and assets as an immutable record, selects through `first-valid`, and updates views from that selected record.

#### ProcessingTool Backend Interaction (ProcessingTool Steps 6-10)

The immutable backend dispatch request contains resolved arguments and contexts, ordered aligned positions, the scoped node, active run context, required invocation identity, and optional reusable-attempt identity.
The scheduler owns cache lookup, publication, dataframe construction, progress, cancellation, and failure semantics around this request.

Worker backends encode the request as `ProcessingTask` with schema `bioimageflow.processing_task.v5`.
The result uses `ProcessingTaskResult` with schema `bioimageflow.processing_result.v5`.
Both envelopes echo task ID, scoped node, invocation ID, optional cache attempt ID, retry number, physical mode and logical `row_consumption` exactly.
The public logical DTOs are `ProcessingTask`, `RowInvocation`, `ConsumedRow`, `OutputGroup` and `ProcessingTaskResult`; there are no historical task/result DTO aliases or wire fallbacks.
A task carries the mandatory portable `declaration` captured from the admitted tool instance's Inputs/Outputs; a successful result carries the actual loaded instance's `declaration_digest`.
The shared semantic projection retains ordered fields, finite portable type descriptors, separate requiredness and nullability, ImageSpec and supported declared bounds; it excludes Python class identity, GUI descriptions and default-object values.
After origin admission and construction, the worker compares its loaded instance's declaration with the task declaration before invoking the scientific row or batch method.
The controller verifies the successful result's declaration digest against that same captured contract before accepting output values or publishing a reusable record.
Declaration mismatch is an execution error through the existing exception channel, not a nullable digest or an error-shaped successful result.
This ProcessingTool admission does not narrow local DataFrameTool dynamic/no-Outputs, known-empty or Passthrough contracts, and does not sandbox constructor/module-initializer effects or seal arbitrary later class and process-global state.
A task contains the actual ordered observation `rows`, a separate typed `batch_arguments` dictionary and ordered genuine `reference_rows`; its execution contexts also carry the admitted exact-file owner projection.
Pure Task5 decoding enforces scratch-context role/index correlations and finite planned-file path/key/member grammar from §3.4 before tool import or scientific callbacks; `process_batch` requires its batch-role context, while optional per-row contexts may remain `None`.
A result contains `groups`, each with ordered `consumed_rows` entries `(position, row_index)` and an output tuple.
Mapped results contain exactly one group per task observation with its exact singleton consumed identity, permitting zero, one or many outputs.
Collective execution requires `process_batch` physical mode and returns exactly one group associated with all actual task observations in order; an empty task has one group with `consumed_rows=()` and may still return outputs.
Result admission checks consumption associations against the task before exposing outputs; it does not infer association from completion order or aggregate row indices.

Observation arguments, batch arguments, reference arguments and result outputs use one recursive typed-value grammar.
`None`, `bool`, `int`, `float`, `str`, and `bytes` are bare leaves.
Plain dictionaries encode as `{kind: "dict", items: [[key, encoded_value], ...]}` with keys of exactly the built-in types `NoneType`, `bool`, `int`, `float`, `str` or `bytes`; lists and tuples encode as `{kind: "list" | "tuple", items: [...]}` and preserve their container type and order.
Every dictionary is encoded as a dictionary node, so a user dictionary resembling a typed descriptor remains a dictionary.
NumPy scalar values remain supported leaves; NumPy scalar keys such as `np.int64`, `np.float64` and `np.str_` are refused rather than coerced into built-in keys.
Paths encode as `{kind: "path", value: string}`.
A `SharedArray` encodes as `{kind: "shared_array", name: token, shape: [nonnegative_integer, ...], dtype: string, scope_id: token}`; decoding validates the reference and constructs an unbound `SharedArray` without allocating, attaching, reading, registering an owner or deleting storage.
Allocation names use `[a-zA-Z0-9_-]{1,96}`; actual scope identities are controller-generated UUID tokens.
Each task has `shared_memory_context`, either null when it has neither shared inputs nor permission to allocate shared outputs, or exactly `{output: descriptor, inputs: [descriptor, ...]}`.
**Accepted target — S10:** An output-only shared-array producer receives an admitted output namespace even when no input reference exists; pure decoding never creates that owner.
Each descriptor contains exactly `scope_id`, `root`, `root_identity`, `owner_id`, `owner_root`, `owner_root_identity`, `max_bytes`, and `max_header_bytes`; identities are captured `[st_dev, st_ino]` pairs and budgets are finite positive integers.
Descriptor validation and typed decoding are pure; the canonical worker explicitly borrows these admitted scopes and binds all observation, batch and auxiliary input references before invoking trusted tool code.
The controller checks task/result correlation and declared output fields before binding outputs; only the task output scope or the exact admitted input references may return.
NumPy arrays encode as `{kind: "ndarray", value: ndarray}` through Wetlands' public numeric-array transport.
NumPy boolean, signed/unsigned integer, floating, and complex scalars encode as `{kind: "numpy_scalar", value: zero_dimensional_ndarray}` and retain dtype, precision, and nonfinite values; NumPy string/bytes scalars normalize to the corresponding bare leaves.
Object-containing dtypes and dtype metadata are refused; cyclic containers, arbitrary dataclasses, unsupported objects, malformed descriptors, and extra descriptor fields are refused.
These codecs apply identically to input arguments and output values; they do not change graph-level IOModel validation or ownership.
Explicit record leaf codecs reuse this same structural traversal: live leaves are admitted before encoding with their original bound owner intact, reconstructed leaves are admitted after decoding, and leaf callbacks cannot introduce a container or unsupported object.
An asset decoder refuses dictionary-key roles before hydration and validates record asset authority; a task grant locator is not a persisted asset authority.
Parsl refuses host-local `SharedArray` references anywhere in task input or result output containers, even though the same references are supported between workers on a shared local host.
Decoders reject unknown schemas or modes, missing or extra fields, malformed origins and paths, invalid scalar types, booleans in integer fields, duplicate positions, and mismatched result correlation.

The independently versioned current `WorkerToolOrigin` grammar is `bioimageflow.worker_tool_origin.v2` and has exactly five variants: installed module, versioned module, shared module, source file, and materialized archive module.
The public classes are `InstalledModuleOrigin`, `VersionedModuleOrigin`, `SharedModuleOrigin`, `SourceFileOrigin` and `ArchiveModuleOrigin`; there are no earlier-origin aliases or wire fallbacks.
Every remote backend uses the same strict origin resolver and processing entry point.
Each origin carries a mandatory `PrimaryContentProof` with portable content digests, explicit owner selectors and represented import locators; operation-owned captured bytes remain separate from this wire proof.
Its scientific projection excludes operational file paths and installation locators while retaining represented member content and owner authority.
The proof represents the selected defining module, its selected finite Python package members and ancestors, and actual inherited constructor and row/batch callback owners, including explicitly represented framework or immutable builtin owners.
An overridden batch callback and its inherited row delegate retain separate owner authority; hashing only the subclass file is insufficient.
Externally defined represented owners retain explicit admitted locators rather than being silently assigned to the selected package.
The worker caches tool instances by the SHA-256 digest of canonical JSON for the complete origin including class name and primary proof, so equal class or module names from different origins cannot collide.
Before importing selected Python, the worker captures and verifies the represented member bytes and compiles and executes those held bytes without an importlib reread or cached-bytecode substitution.
`execute_processing_task` retains one held-byte admission and its import finder through row or batch callbacks and result handling, including first-time imports of represented primary helpers during scientific execution.
These finder scopes serialize within one process; separate WorkerPool processes remain parallel.
`load_worker_tool` covers admission, construction and instance reuse within its own scope, which ends when it returns the instance.
The proof's content facts are portable across supported Python minors; resident-code comparison is local to each interpreter and never requires the controller's bytecode digest to equal worker bytecode.
The selected module and the tool class's actual defining module must belong to the selected source file, package root or installed distribution members; a re-export does not bypass that admission.
Single-file shared/archive origins retain exact single-file membership rather than requiring a nonexistent package directory.
An unadmitted preexisting synthetic source namespace is not executable authority merely because its file path matches; refusal preserves that module, while any reuse must retain the exact owning loader's source admission.
Only successful tool admission and construction publishes an instance into the worker cache; failed loading or construction removes new source/version-scoped modules without removing preexisting namespace owners.
Before construction, the worker admits the represented resident class and constructor/callback owners against the captured member bytes.
After initial construction, it validates the instance's bound scientific callbacks against that proof before publishing the cached instance.
Subsequent tasks with the same complete origin reuse the held primary/class/instance admission and captured-byte import scope until explicit instance retirement or worker-process replacement.
A mismatched selected member, stale resident class or concrete constructor-induced callback replacement at initial admission is refused before publication or scientific execution.
Supported edits use a new captured source generation; mutation of already admitted installed files or callbacks is outside the generation contract.
Refusal preserves preexisting namespace owners instead of unloading them to conceal a conflict; fresh owned failed-import publication retains the existing explicit retry contract.
Shared origins with one canonical module name and conflicting roots therefore refuse the later root while retaining the first proven namespace and instance; they do not promise generic same-name Shared coexistence.
Versioned private namespaces and archive content-scoped namespaces retain their independent coexistence contract.
Before reusable cache lookup, the controller admits the actual executable authority for the selected local execution strategy.
Captured custom-source bytes provide one content authority for Direct and managed execution; ordinary Direct runtime-callable authority and ordinary source-backed managed captured-source authority are distinct.
Direct identity describes actual callable code and constants, nested code, defaults and closure values, and representable referenced literal globals and same-source helper functions.
Representable literal evidence includes slice values through recursively captured start, stop and step components, including Python 3.14 compiler constants. Cyclic or unsupported components are rejected, and mutable components remain unresolved in immutable global or closure evidence.
For a Direct ProcessingTool, that identity includes both actual supported `process_row` and `process_batch` callbacks even when dispatch selects an overridden batch callback.
An unchanged batch callback delegating to `self.process_row` therefore retains the row callback's supported code and closure authority; changing its captured factor selects a new scientific key and record.
Dispatch still selects the declared row or batch strategy independently of which callback roots contribute to identity.
A source-bound Direct tool carries its supported runtime callback facts alongside its admitted source digest; a DataFrameTool includes both actual `merge_dataframes` and `transform` callbacks, including inherited owners outside the selected source file.
Managed editable/unmanaged primary admission freshly captures represented source bytes and checks resident callable/literal/helper parity before first use.
Installed classes reuse their held package and RECORD-owned inherited-source facts; external editable inherited owners remain freshly captured within each operation; scientific identity is never refreshed from newer disk bytes for an older admitted class, and explicit retirement prevents its use by a new operation.
Versioned and explicitly selected installed origins carry that same portable primary-content authority together with their admitted distribution membership and version, declared recipe and controller admission facts.
Source, shared, versioned and archive origins are selected automatically through their usual Workflow paths.
Installed origins remain explicit through `resolve_worker_tool_origin(tool, installed_distribution=...)` in `bioimageflow.worker_origins` and the SDK loader/task surface; discovering installed metadata does not silently select an Installed origin for a Workflow.
The processing task also attests the supported portable Inputs/Outputs declaration against the loaded instance before scientific computation; neither declaration nor primary proof attests arbitrary class state or undoes initializer/constructor side effects.
Captured custom-source bytes provide stronger source authority without sealing arbitrary later class or module state.
These bounded checks establish represented primary-content parity or precise conflict refusal, not arbitrary dynamic-initializer or process-global isolation, whole-installed-environment equality, or unrepresented transitive dependency closure for installed, shared or versioned origins.
Existing origin selectors, ordinary programmatic Direct tools and normal caching remain supported; labels, selectors and development-only current-source inspection are not substitutes for actual admitted executable identity.

Before managed Processing cache lookup, the engine admits the selected ready runtime through its public Wetlands owner using the same augmented recipe, including the authoritative Core dependency, that dispatch will consume.
The public `RuntimeContentReceipt` owns normalized interpreter, installed-content and resolved-artifact facts; its generation, recipe and lockfile identities fence the selected ready owner without substituting for scientific content.
Ready inspection and planning do not provision, start scientific workers or spawn a content probe; actual execution may prepare a missing or stale owned runtime before deriving the key, while scientific worker startup remains unnecessary for a reusable hit.
Later managed cache decisions and dispatch validate the admitted receipt's current-generation fence without rescanning installed content, rather than silently switching to another runtime after cache admission.
The public `WetlandsEnvManager.admit_runtime(spec, provision=..., admissions=..., replace_stale=False, on_preparation=..., on_provision_event=..., on_removal_event=..., scoped_node_path=None)` provides that worker-free preparation boundary to application adapters.
The engine supplies the canonical recursive executable node path, matching progress and retained job identities, before runtime admission and independently on `submit_processing_task(..., scoped_node_path=...)`; this is not a display label or an inference from the environment name or most recently started node.
Each actually emitted frozen `EnvironmentPreparation` carries that call's `scoped_node_path`, while provisioning and removal observers may capture the same explicit call scope without changing the public Wetlands operation event.
Standalone lifecycle callers may leave the scope `None`.
Scope is transient observation identity and does not enter environment recipes, runtime receipts, admission memoization, scientific keys or worker task serialization.
Parallel nodes sharing one environment retain their independent call scopes even when they share the same admitted receipt; a memoized admission does not emit another preparation event merely to report scope.
Runtime preparation may precede the node's scientific `started` event, so a host can show a waiting job's setup phase without inventing scientific execution or attributing it to a previously completed node.
`replace_stale=True` requires `provision=True` and authorizes only the selected managed stale recipe before its first admission, never a forced matching rebuild or replacement of a held receipt; the caller owns the authorization policy.
The target and augmented recipe are captured before observers or lifecycle effects; preparation reports creating, updating or ready-content reuse, while provisioning and removal have separate public operation observers.
Successful physical pool close drains only its selected grants before removal; failed close retains the pool and grants for retry and prevents removal, provisioning and startup.
Preparation failures precede destructive effects, and removal/provisioning interruption uses the same listener detachment, cancellation and independent public-completion ownership as explicit recreation while preserving the primary interruption.
Memoized receipts are fenced again without repeating content capture or preparation, and failed preparation stores no new receipt; a committed removal has no rollback.
`provision=False` performs no writes or worker startup, and pool handoff rejects simultaneous receipt use and requested replacement.
This bounded receipt describes owner-managed ready content, independently of the selected primary-content proof; it does not describe arbitrary external filesystem tampering or universal native relocation.
Editable source roots require fresh operation-owned live-source admission; a changed admitted footprint is refused until explicit owned retirement and reprovisioning, without hot reloading or claiming arbitrary Python state sealing.

Direct invokes the shared output-normalization path locally.
Wetlands submits the core task entry point to its selected environment.
Parsl wraps the same core entry point in an explicit-DFK Python app bound to the selected executor label.
Backend routing metadata is outside the worker envelope.

### 5.3 DataFrame Semantics

Numeric-looking index strings remain strings; canonical values retain integer signedness, dtype, precision and nonfinite meaning without generic table coercion.
Mapped/collective input semantics are orthogonal to physical batching and output cardinality.
Isolated collective inference, training and aggregate outputs use one all-consumed output group, including empty-input artifacts, without aggregate replication or relocation to the main process.
Each assembled/persisted result retains a separate `row_relation`: logical `row_consumption`, explicit `output_domain`, `domain_kind` (`source`, `aggregate` or `merge`) and compact group associations containing ordered consumed rows and output indices.
A collective relation stores its whole consumed batch once, even when it has many outputs; auxiliary selected references remain separate provenance inputs.
Collective output indices use a stable scoped-node/result-key-qualified aggregate domain and output ordinal, not a selected input parent, record ID or random invocation identity.
Mapped descendants inherit their admitted input domain, including aggregate-derived domains; each mapped group retains its exact input identity and expansion children.
Alignment reads the pinned/live admitted relation, never DataFrame attributes or a later current-pointer lookup; aggregate and observation domains require an explicit merge such as CrossJoin, even if coarse graph ancestry overlaps.
An explicit CrossJoin combines a selected model/aggregate record with training images or a different prediction dataset; the model remains one selected record and consumer rows are the explicitly requested Cartesian product.
DataFrame transforms/explicit merges may define a new domain with conservative whole-input selected-record association; arbitrary custom index equality or reset ordinals do not prove exact row lineage.
These relation guarantees are separate from array publication acceptance and exact shared-array group release in §8. DataFrame hooks receive execution-owned working inputs as specified in §5.2; this does not freeze every caller-visible DataFrame or arbitrary Python object.

- **No column carry-forward (ProcessingTool):** A ProcessingTool's output DataFrame contains **only** the columns declared in its `Outputs` class, plus the row index. Upstream columns are not carried forward. Downstream tools that need upstream data reference the originating node directly (e.g., `raw["path"]`). This makes output schemas deterministic — a node's output depends only on its own `Outputs` declaration, never on what happens upstream.
- **DataFrameTool output:** A DataFrameTool's output DataFrame is whatever `transform()` returns. The tool author decides which columns to include. This is where intentional carry-forward happens — tools like `FilterRows` naturally preserve all input columns, while tools like `CountLabelOverlaps` may produce entirely new schemas.
- **Transport:** Pandas DataFrames remain on the orchestrator side; ProcessingTool tasks/results carry ordered row DTOs with logical argument/output dictionaries encoded through the current Core typed-value protocol.
- **Index:** A mapped result preserves its input data-item identity, with explicit child indices for expansion. DataFrame transforms and collectively computed aggregates may define a new lineage while retaining explicit association to the consumed source rows; aggregate identity must not masquerade as one arbitrarily selected input parent.
- **Index alignment:** When a ProcessingTool references columns from multiple upstream nodes via ColumnRefs, the engine aligns values by index. If one upstream has a finer-grained index (due to explosion), the coarser index is expanded using parent-index lookup. For example, if `raw` has index `[0, 1, 2]` and `tiles` has index `[0::0, 0::1, 1::0, 1::1, 2::0, 2::1]`, referencing both aligns `raw[0]` with `tiles[0::0]` and `tiles[0::1]`, etc. If upstream indices have no common lineage (e.g., two independent `load_images` calls), the engine raises `IndexAlignmentError`. **Divergent sibling explosions** (same parent row exploded differently by two sibling nodes, e.g., Node A produces `0::0, 0::1` and Node B produces `0::0, 0::1, 0::2`) also raise `IndexAlignmentError` — the user must insert a merge DataFrameTool (e.g., `CrossJoin`) to explicitly define the combination.
- **Explosion and the `::` separator:** When `process_row` returns multiple outputs for a single row, the engine extends the index using `::` as the explosion separator: `"<parent>::0"`, `"<parent>::1"`, etc. Successive explosions nest naturally: `"img_001::0::2"` means "image img_001, first split, third tile." The `::` sequence is **reserved** — source nodes must not produce indices containing `::`. For `ProcessingTool` sources, the engine controls index assignment. For `DataFrameTool` sources, the engine validates the returned DataFrame's index at execution time.

  Lineage helpers are provided in `bioimageflow_core.arguments`:

  ```python
  def parse_index_lineage(index: str) -> list[str]:
      """Split an exploded index into its lineage components."""
      return index.split("::")

  def parent_index(index: str) -> str:
      """Return the parent index (strip last explosion level)."""
      parts = index.split("::")
      return "::".join(parts[:-1]) if len(parts) > 1 else index
  ```

---

## 6. Result Keys, Caching, and Provenance

### 6.1 Result Key

Before reusable cache lookup, each node derives a result key when every consumed upstream selected record is known.
The result key answers: "what computation is this, over which exact selected upstream records?"

Result-key material includes every value that can affect logical output and cache validity:

- BioImageFlow cache schema version.
- Workflow or workflow-fragment identity when relevant.
- Node definition identity.
- Admitted executable identity for the selected execution strategy, together with descriptive tool identity and version.
- Environment dependency hash.
- Admitted managed-runtime content for managed Processing execution, when applicable.
- Normalized parameters and statically declared input bindings or selectors.
- Selected upstream record references for every cacheable upstream value consumed by the node.
- Recursive provider/selector recipes for values published through workflow boundaries, resolved to selected real-provider records at runtime.
- Canonical logical digests for root DataFrame inputs.
- Declared external references consumed by the node.
- Output contract version when output schema changes affect cache compatibility.

The key retains the captured declared tool/distribution version token and the instance's semantic Inputs/Outputs contract: portable `type_spec`, requiredness, nullability, image metadata and supported declared bounds, distinguishing dynamic Outputs absence, known-empty schemas and Passthrough declarations without hashing GUI descriptions or invoking a dynamic resolver merely for identity.
These declaration facts reuse the effective definition capture rather than copying default values or shared-array owners again; arbitrary custom annotation-validator closure remains explicitly unproved.
The key includes the current declaration-attestation version so a reusable record created without that admission cannot bypass the current worker contract.
Managed Processing keys include the admitted portable primary-content facts and their proof grammar; an earlier record without represented primary admission cannot bypass this contract.
Controlled replacement of selected installed content or a supported edit to represented source/inherited owners requires a new admission and the corresponding content key.
A retired controller class is refused for new operations; an admitted class keeps its captured identity until retirement and never adopts newly read disk bytes.
ProcessingTool and DataFrameTool keys also carry `execution_contract`, currently `bioimageflow.execution.v3`, so changes to framework execution semantics invalidate earlier records even when the tool source and declaration are unchanged.
This semantic epoch changes only when execution behavior requires invalidation; pure performance changes do not advance it, and it introduces no cache-format migration.
For managed Processing execution, `managed_runtime` retains the receipt's detached scientific facts and `content_digest`; generation IDs, raw recipe/lockfile hashes and operational paths are not scientific content salts.
With the same declared recipe and other key facts, identical admitted content recreated in a new operational generation retains normal reuse, while changed admitted runtime content cannot reuse an earlier computation merely because the declared recipe and lockfile hash are unchanged.
Nodes sharing one augmented runtime recipe share its admission within one operation; the next operation refreshes that authority rather than inheriting a global memo.
The supported declaration and represented primary parity checks are specified in Section 5.2; controller key facts do not establish whole-class, constructor/module-initializer or arbitrary post-load class-state sealing.
The result key must not include run IDs, invocation IDs, attempt IDs, task IDs, executor or scheduler metadata, wall-clock timestamps, hostnames, process IDs, absolute runtime paths, Parquet transport digests, shared-memory segment names, or human-facing run-view paths.
Logical DataFrame identity reads exact cells within each column, preserving its declared dtype and value rather than promoting a mixed numeric row to floating point.
Adjacent large integers remain distinct even beside floating-point columns; signed and unsigned values retain the existing dtype-aware logical representation.
Data loaded for execution keeps declared string values such as `"001"` as strings rather than implicitly converting them to numbers.
Lists and tuples in semantic values or environment dependencies retain their declared order, including ordered channel selections; only genuinely unordered sets use canonical sorting.
Actual declared field values for source and column-bound ProcessingTools and DataFrameTool parameters use the same finite portable-value identity as reusable cells, preserving list versus tuple kind, exact built-in dictionary key types, bytes and numeric scalar facts rather than approximating them through generic JSON.
An omitted default enters that identity as its captured effective value; an equal explicit value retains normal reuse.
This value projection does not replace the separate structural authorities for bindings, templates, workflow configuration, executable facts or provenance.
These rules preserve the existing scalar, dtype and nonfinite-value identity grammar and do not claim verified executable-content identity from a class selector or package label.
Compilation retains provider/selector recipes without substituting workflow-boundary diagnostic signatures.
Planning reports `PENDING_UPSTREAM` while a recipe depends on an unresolved selection.
Compilation and planning may retain an optional signature and report `PENDING_UPSTREAM` until provider selections exist.
During actual Workflow Processing execution, an unavailable consumed provider selection is an invariant error before attempt-workspace acquisition or scientific dispatch (§5.2).
When a local DataFrameTool's selected-provider identity is unavailable, its current execution path performs no reusable lookup or publication; downstream Processing still requires its own admitted selection.
This does not redefine the independent public Storage transient-workspace or launcher transient-return contracts.

Result keys are stored under the canonical cache root:

```text
storage_path/cache/v1/results/<result-shard>/<result-key>/
```

`NodePlan.logical_signature` exposes a diagnostic value when callers need it.
Public cache APIs use result keys and selected record IDs.
Callers should treat `NodePlan.final_result_key` as the public opaque cache token and should not parse or persist the diagnostic logical signature.

### 6.2 Current Record Selection

Published node outputs are immutable records under a result-key directory.
`current.json` selects the reusable record for that result key.

If `current.json` is missing, cache lookup treats the result key as a miss.
If `current.json` is corrupt, points outside the result-key directory, points to a missing record, or points to a record whose manifest is invalid, cache lookup raises a cache corruption error.
Normal lookup must not repair corrupt `current.json` silently, must not choose a record by filesystem iteration, and must not replace an invalid current pointer during publication.
Planning is the diagnostic exception: it catches `CacheCorruptionError` for the affected node, returns `NodePlanStatus.CORRUPT` with a diagnostic, and keeps projecting other branches.
Execution and ordinary cache lookup continue to raise strictly.
Invalidating a corrupt selection removes its current pointer and moves a safely identified invalid record directory into per-result quarantine so deterministic recomputation cannot collide with the corrupt immutable record ID.

V1 uses one current-record policy: `first-valid`.
If two workers publish different records for the same result key, the first valid current record remains selected and later differing records are conflicts or alternates.
Downstream execution must consume the selected current record, not a non-current candidate produced by the same run.
Publication validates a complete private `records/.candidate.<attempt-id>.<nonce>/<record-id>/` tree before atomically renaming it into the immutable records namespace.
Current selection uses an atomic hard-link create-if-absent operation; a losing publisher validates and loads the selected winner before continuing downstream.
Lookup captures one current pointer, then admits the exact selected record through its manifest and record DataFrame reads without consulting the current pointer again.
Publication binds the actual first-valid winner selected by that publication decision, including when another candidate wins.
When its own candidate is selected, cold publication may reuse already accepted sealed SharedArray allocations represented by the emitted assets, including finite nested leaves, after exact record admission validates the canonical stored frame, manifest, asset bytes and record address.
Reuse requires the exact emitted asset path and matching column, row, shape, dtype and asset metadata; it preserves the canonical stored scalar, path, container and index values rather than substituting the producer DataFrame.
Another selected candidate hydrates the winner's assets normally, and corrupt own-candidate records still refuse before reuse.
The loaded DataFrame, result key, record ID, detached admitted manifest metadata and exact record address travel together as one selected-result binding.
Execution outcomes, progress events, downstream identity and provenance, run views and exports use that binding rather than recapturing a later current pointer.
A pointer change after a record has been loaded affects later independent selections; it does not relabel the already consumed DataFrame or redirect that execution's recorded outputs.
Binding metadata is owned by the selection. Selected provider frames are not passed as mutable working inputs to DataFrame hooks; execution owns finite list/tuple/dictionary working values before a custom merge can mutate their contents, while native/shared leaves retain the ownership rules in §8.3.
This does not freeze every caller-visible DataFrame, external asset or arbitrary Python object, or revoke existing external writable views.

Each reusable record manifest stores `dataframe.logical_digest`, `dataframe.logical_schema`, and `dataframe.transport_digest`.
Logical fields determine record identity.
The transport digest validates the Parquet bytes but never changes record identity.
The worker typed-container grammar in §5.2 is distinct from reusable DataFrame-cell transport.
Reusable records admit finite list, tuple and dictionary cells through the structural grammar in §5.2, preserving container kind, nesting, item order, exact built-in primitive key types and supported scalar facts, including NumPy scalar dtype, nonfinite values, signed zero and bytes.
A container-valued `Outputs` field occupies one DataFrame cell; an outer `list[Outputs]` instead expands output rows according to the mapped or collective contract.
Nested paths and native/shared array leaves use the existing validated record asset roles and hydration authority, retaining their scientific values and applicable ownership; persisted records do not replay task grant locators as asset identities.
Cold publication and warm hydration preserve the same finite values and logical identity without stringification, pickle, arbitrary Python object support or silent coercion.
Loading validates both the bytes and the recomputed logical values.

### 6.3 Executable Changes

Normal execution and planning use the admitted executable identity described in Section 6.1.
A changed admitted callable or captured source selects a different reusable computation without requiring a separate development flag or a package version bump.
Unchanged admitted computation retains normal cache reuse; inspection of a later mutable source file is not its executable authority.

### 6.4 Limitations

- **Path-based external references:** V1 external reference identity is path-based, not content-based. If an input file is modified without changing its path, the cache may report a false hit. Users can manually invalidate affected nodes when needed.
- **Transitive dependency changes:** The environment dependency hash catches declared version spec changes, such as `cellpose==3.0` to `cellpose==4.0`.
  Managed Processing also keys the content represented by its admitted ready-runtime receipt, so changed represented content is not excused by an unchanged recipe or lockfile hash.
  Selected primary Python members and inherited represented callback/constructor owners use the separate primary proof in Section 5.2; selectors, unchanged package versions and resident namespace membership cannot substitute for that content authority.
  Dependency or process-state closure outside those admitted facts remains unproved; retain manual declared-version invalidation or explicit invalidation for unrepresented changes, without treating this limitation as permission for a concrete mismatch between resident callable code or representable referenced literal/helper values and admitted executable authority.

### 6.5 Pre-execution Planning

A plan is a fresh diagnostic snapshot, not a guarantee that selection cannot change before compute.
Execution and publication retain the exact selected-result binding described in Section 6.2, independently of subsequent current-pointer changes.
An engine owns one active operation: planning through an engine with an active computation or step iterator is refused before mutating that operation's admissions; planning after completion uses a fresh snapshot.

`Workflow.plan()` exposes cache status and selected-record information without executing nodes.
Callers that need to report cache state should use `plan()` rather than reimplementing result-key composition.
Planning admits the exact selected record and its asset integrity without hydrating native or shared array values, creating a controller array owner or allocating array backings.
Record admission may still read, hash and validate stored array assets; metadata-only planning does not skip corruption checks or promise zero asset reads.
Ordinary computation continues to hydrate the admitted selected values under its controller owner.

```python
from bioimageflow import NodePlan, NodePlanStatus
plan: dict[str, NodePlan] = workflow.plan()
for name, entry in plan.items():
    assert isinstance(entry, NodePlan)
    # entry.node_name, entry.final_result_key, entry.selected_record_id, entry.status, entry.upstream, entry.logical_signature
    # entry.cached / entry.skipped: boolean shortcuts derived from status
```

`NodePlan` is a frozen dataclass with fields `node_name`, `final_result_key`, `selected_record_id`, `status` (a `NodePlanStatus`), `upstream` (tuple of upstream scoped names), `pending_upstreams` (tuple of upstream scoped names whose selected records are not known yet), `logical_signature` (a diagnostic value, not a cache key), and optional `diagnostic` text.
The `cached` and `skipped` booleans are read-only shortcuts (`cached == status is CACHED`, `skipped == status is SKIPPED`).
`NodePlanStatus` values:

| Status | Meaning |
|--------|---------|
| `CACHED` | `current.json` selects a valid reusable record for the final result key; `compute()` would short-circuit if it consumes the same upstream record references. |
| `PRIOR_SELECTION_MISS` | The planned final result key has no selected current record, but the same node has another selected current record from prior result-key material. |
| `UNEXECUTED` | No reusable record exists yet for this node/result lineage. |
| `SKIPPED` | Node is disabled, or its upstream chain contains a disabled node. `final_result_key` and `selected_record_id` are `None`. |
| `PENDING_UPSTREAM` | At least one consumed upstream selected record is not known until that upstream executes. `final_result_key` is `None`. |
| `PENDING_RUNTIME` | The configured managed Processing runtime has no current admitted ready content. Planning does not provision or start it; `final_result_key` and `selected_record_id` are `None`. |
| `CORRUPT` | Planning found corrupt cache metadata or a corrupt selected record for this node. `diagnostic` describes the failure; downstream nodes remain projectable, while cache lookup and execution still raise strictly. |

Nested workflow tools appear under scoped names `"workflow_node/internal_name"`.
The outer workflow-node entry is `CORRUPT` when an internal node is corrupt, is `CACHED` only when every internal node is `CACHED` or `SKIPPED`, and is otherwise `PENDING_UPSTREAM` or `UNEXECUTED` according to the internal state.
`plan()` never launches a Wetlands environment.
It raises `CycleInWorkflowError` (a `ValueError` subclass exposing `.nodes: list[str]`) on a cyclic graph; call `workflow.validate()` first if a cycle is possible.

---

### 6.6 Validation Error Reference

`ValidationError` is a frozen dataclass produced by:

- `Workflow.capture_errors()` — for construction-time errors when the context is active.
- `Workflow.from_dict(data, storage_path=..., partial=True)` — for tool-resolution and per-node construction failures during deserialization (also accessible via `wf.errors` and `wf.failed_nodes` after the call).
- `Workflow.validate()` — for post-construction checks.
- `WorkflowSession.validate()` — same validation intent as `Workflow.validate()`; reuse must not retain stale errors after a meaning-changing session edit.

```python
from bioimageflow import ValidationError, ValidationErrorKind

@dataclass(frozen=True)
class ValidationError:
    kind: ValidationErrorKind
    message: str
    node: str | None = None
    field: str | None = None
    edge: tuple[str, str, str] | None = None        # (from_node, to_node, field)
    edge_id: str | None = None                      # opaque GUI-supplied id (see §4.2)
    path: tuple[str, ...] = ()                      # nested workflow scope, root → leaf
```

`edge_id` carries the optional `id` value that GUIs attach to edges in the wire format (see [§4.2 / Wire format](#42-nodes-and-edges)). When an error is raised against an edge that has an `id`, the library copies that id onto the `ValidationError`. This is the disambiguator for cases like positional args, where multiple edges share the same `(from, to, field)` triple by construction. `edge_id` is also part of the deduplication key inside `validate()` — two errors that differ only by their `edge_id` are reported as distinct.

**The library never raises `ValidationError`.** It raises the existing domain exceptions (`BindingError`, `ColumnNotFoundError`, `IndexAlignmentError`, `SourceToolUpstreamError`, `ValueError` for duplicate names, `CycleInWorkflowError` for cycles in `plan()`) unless an error-collector is active.

**`ValidationErrorKind` values and origins:**

| Kind | Produced when |
|------|----------------|
| `cycle` | Graph contains a cycle. Detected by `validate()`; `from_dict(partial=True)` also reports on serialized cycles. `plan()` raises `CycleInWorkflowError` instead. |
| `type_mismatch` | Upstream output's `ImageSpec` is incompatible with the downstream input's `ImageSpec`. |
| `missing_input` | A required input has no column binding, no constant, and no `Inputs` default. Also reported for serialized edges referencing an unknown upstream node. |
| `unknown_input` | A keyword argument does not correspond to any declared `Inputs` field. |
| `column_not_found` | A `ColumnRef` targets a column that does not exist in the upstream's `Outputs`. |
| `parameter_invalid` | A constant value fails Pydantic validation against its `Inputs` annotation. Produced only by `validate()` (and the module-level `validate_parameters()` helper). |
| `unknown_tool` | `from_dict` could not resolve the tool module / class / versioned package. |
| `duplicate_name` | Two nodes in the workflow share the same name. |
| `environment_incompatible` | A processing environment's explicit `bioimageflow-core` requirement conflicts with the orchestrator's authoritative exact published version or configured local source. |
| `construction_failed` | Catch-all for unexpected failures during node construction (e.g., the tool class's `__init__` raised). |
| `source_tool_upstream` | A source `DataFrameTool` (`accepts_upstream = False`) was constructed with positional upstream arguments. |

Mapping to existing exceptions:

- `BindingError` → `missing_input` (default), `type_mismatch`, or `unknown_input`, depending on the failure context.
- `ColumnNotFoundError` → `column_not_found`.
- `IndexAlignmentError` → `construction_failed`.
- `SourceToolUpstreamError` → `source_tool_upstream`.

Helpers are provided on each domain exception — `.to_validation_error(node, field=..., kind=...)` — for callers who want to convert an exception they caught into a `ValidationError` with the appropriate kind.

The module-level helper `bioimageflow.validate_parameters(tool_class, parameters)` returns `list[ValidationError]` for a single node's constants without needing a Workflow. The module-level helper `bioimageflow.check_type_compat(node, field, col_ref)` returns `ValidationError | None` for a single column binding. `bioimageflow.serialize_image_spec(spec)` returns a JSON-friendly dict representation of an `ImageSpec` (`{"semantics": [...], "layouts": [...], "dtypes": [...], "formats": [...]}` with enum value strings) — exposed in `get_inputs_schema(tool)[field]["image_spec_serialized"]` for GUI use.

**Tool-level wire-format schema.** Use the class-based `serialize_input_schema()` and `serialize_output_schema()` contracts in [§2.4](#24-type-compatibility), including their default/nullability distinction, GUI hints, and `Passthrough` marker.

---

## 7. File Management

The example URL downloaders store files under managed assets using the complete source URL, including its query, as identity and a safe parsed-path basename for the file.
Distinct same-basename URLs cannot reuse each other's bytes; an identical URL may reuse its owned local file without a remote freshness claim.

### 7.1 Output Templating Engine

BioImageFlow resolves explicit ProcessingTool file destinations before dispatch and refuses conflicting declared owners before the affected node starts scientific work.
DataFrameTool path columns are returned values, not writable declarations.

**Template declaration rule:** `Template("...", group=...)` declares an exact writable destination on a Path-based output (`Path` or `Annotated[Path, ...]`).
`PathBase("...")` declares a naming base whose generated paths are chosen by the tool.
A bare Path output is a returned reference and receives no implicit template.
Overrides replace an explicitly declared pattern; they cannot turn a reference into a write or change its group.
Non-path fields cannot declare either marker; plain string or Path defaults containing template expressions remain invalid.

`FileGroup.per_row()` declares one potential file per actual observation position, independently of its display index string.
`FileGroup.once()` declares one potential file for the invocation.
`FileGroup.by("input", ...)` declares one potential file per distinct admitted scalar/path key tuple, using full typed input values rather than filename stems.
Mapped templates default to `per_row()`; collective templates declare their group explicitly.
`process_row` supports per-row destinations only; a whole-node `process_batch` supports any group under either row-consumption mode, without splitting shared writes into independently dispatched chunks.
`RowConsumption` continues to describe input independence and record lineage rather than file count.

Members of one owner `(invocation, output field, group identity)` must resolve to one path.
Different owners in the same assets namespace must resolve to different normalized paths, including different output fields.
Mosaic's tiles share one `once()` owner; TracksToLabels groups by full `label_image` and rejects distinct source owners with the same rendered filename.
Actual selected reference-only sources establish keyed owners without synthetic observations or Cartesian products of unrelated reference fields.
Empty-input callback behavior retains the existing row-consumption contract; declaring a file alone does not request execution.
One planned file may be referenced by many records or retained as a manifest-only artifact when no records are returned.

Batch callbacks consume admitted groups through `context.output_files[field]`, whose immutable `PlannedFile` entries contain `path`, `group_index`, named key values, and observation/reference member positions.
Row arguments retain applicable resolved destinations, and `once()` destinations are also available in batch arguments.
Missing key values and unresolved template variables refuse explicitly; the engine does not choose an arbitrary representative input to make a grouped template appear valid.

**Available template variables:**

| Variable                   | Description                                            |
|---------------------------|--------------------------------------------------------|
| `{node_name}`             | Name of the current node/step                          |
| `{row_index}`             | Global index of the item in the DataFrame              |
| `{group_index}`           | Deterministic filename-safe ordinal of this field's file group |
| `{<input_field>.name}`    | Original filename of the named input path field        |
| `{<input_field>.stem}`    | Filename without extension                             |
| `{<input_field>.ext}`     | Last file extension (e.g., `.gz`)                      |
| `{<input_field>.exts}`    | All file extensions (e.g., `.tar.gz`)                  |
| `{<input_field>}`         | Value of an input field, useful for scalar parameters  |
| `{column:<column_name>}`  | Value from the named DataFrame column for this row     |
| `{timestamp}`             | Execution timestamp                                    |

Path attributes (`.name`, `.stem`, `.ext`, `.exts`) require a Path-based `Inputs` field.
Bare `{<input_field>}` may use an admitted scalar field without granting path attributes.
**Accepted target — S08:** Known missing variables and unsafe paths refuse before effects; deferred values resolve before the affected dispatch.
Capture timestamp and template inputs once for the invocation, reject overlapping writers/colliding resolved outputs, and keep zero-row assets or scalar facts in manifests without fabricating dataframe rows.

**Group index:** Per-row groups follow admitted observation order; keyed groups follow first occurrence in observations, then unseen eligible reference groups; a once group uses `0`.
All members of a group receive the same index.
It is deterministic for the admitted inputs, not a persistent source identifier across changed selections or order.

**`{ext}` resolution:** If the tool has exactly one input path field, `{ext}` resolves to its extension. Otherwise (zero or multiple input paths), `{ext}` resolves to an empty string — the tool author must specify the extension explicitly in the template (e.g., `.tif` or `{input_image.ext}`).

**Example:**
```python
class Outputs(IOModel):
    mask: Annotated[Path, ImageSpec(semantics={Semantic.LABEL})] = Template("{input_image.stem}_mask_{row_index}.png")
```
For a row where `input_image` is `/data/cell_01.tif` and `row_index` is `3`, this resolves to `cell_01_mask_3.png`.

**1-to-N output naming:** Many records may reference one admitted exact file.
A tool deriving additional filenames explicitly uses `PathBase`, for example `tile: Path = PathBase("{input_image.stem}_tile_{row_index}.tif")`.
The engine builds the DataFrame from returned paths; it does not promise complete pre-write collision detection for naming bases or undeclared internal writes.
Returned exact-template paths must belong to the admitted owner for their field and applicable row scope before publication.
This is a cooperative execution contract, not a filesystem sandbox for arbitrary Python.

`OutputPathCollisionError` reports different owners targeting one path with code `output_path_collision`.
`OutputGroupDestinationMismatchError` reports one owner targeting different paths with code `output_group_destination_mismatch`.
Structured reports retain effective templates, group identity, accurate counts and bounded literal/token expansion examples.
Bounded lightweight evidence checks proposed overrides with the same resolver without retaining image arrays or workers; unavailable complete evidence cannot certify a correction.
Neither error authorizes automatic renaming or overwriting.
Processing identity includes explicit output roles, grouping and a versioned contract, preventing unsafe historical records from becoming newly verified cache hits while retaining old read/export access.

### 7.2 Directory Structure

The runtime storage layout is rooted at `Workflow.storage_path`.
When the platform runs a saved workflow, it passes `<workflow-directory>/results/` as the required runtime storage path.
The following project layout contains reusable tools, saved workflows, user data, and co-located results.
Workflow-owned archive sources use the host materialization layout described in [§3.12](#312-project-local-custom-tools); neither authoring layout changes the runtime storage contract.

```text
workspace/
  tools/
  workflows/
    <folder>/<workflow>/
      workflow.json
      results/
        ... runtime storage layout below ...
  data/
```

```text
/workflow_storage_root/
  cache/
    v1/
      results/
        <result-shard>/
          <result-key>/
            attempts/
              <attempt-id>/
                attempt.json
                staging/
                  dataframe.parquet
                  dataframe.csv           # optional debug artifact
                  assets/
                  work/
            records/
              <record-id>/
                manifest.json
                dataframe.parquet
                dataframe.csv             # optional debug artifact
                assets/
            current.json
            conflicts/
      transient/
        runs/
          <run-id>/
            nodes/
              <node-key>/
                <invocation-id>/
                  invocation.json
                  assets/
                  work/
                  failed.json            # optional
  diagnostics/
    v1/
      runs/
        <run-id>/
          nodes/
            <node-key>/
              <invocation-id>/
                tasks/
                  <task-id>.json
  views/
    runs/
      <run-id>/
        run.json
        nodes/
          <node-key>/
            result.json
            record.bioimageflow-link.json
            outputs/
      latest-success.bioimageflow-link.json
    latest/
      <node-key>.bioimageflow-link.json
  outputs/
    runs/
    latest/
```

`cache/v1/` is the canonical machine-readable cache root.
Reusable records are immutable once published.
Explicit public Storage transient workspaces and launcher-returned transient assets remain confined and retained until caller-owned writer-safe cleanup; ordinary admitted Workflow Processing does not select this mode.
Reusable attempts carry required running and terminal lifecycle metadata in `attempt.json`.
An allocated DataFrame publication attempt becomes failed or cancelled when publication fails; a transform failure before attempt allocation does not invent an attempt.
After correlation checks, an identical terminal status and error type may be written idempotently; conflicting terminal facts refuse, and owned persistence retry checks the captured attempt-directory identity before writing.
If terminal metadata persistence fails, the exact owned run or attempt remains pending cleanup with detached diagnostics and explicit retry authority, without claiming successful publication or physical resource retirement.
Backend task metadata is terminalized after future observation under `diagnostics/v1/` and never contributes to result keys or immutable record IDs.
`views/runs/` and `views/latest/` are portable JSON views over selected cache records and must not be used to decide cache hits.
`Storage.read_latest_node_result(node_key)` admits the latest successful per-node view and returns a typed `RunNodeResult`, or `None` only when its latest pointer is absent.
That per-node view may select different runs for different nodes; it is separate from the latest fully successful workflow run.
Documentation preview operations hold one selected result key and record ID, then use one `Storage.load_record` admission for the table, metadata and path addresses; a later pointer update affects later operations only.
Run and latest views use pointer files by default (`*.bioimageflow-link.json`) so the layout works on filesystems and platforms where symlinks are unavailable or inconvenient.
`outputs/runs/` and `outputs/latest/` contain optional materialized human-facing files created by `Workflow(storage_path=..., output_view=...)`, `Workflow.export_outputs(...)`, the top-level `bioimageflow.export_outputs(...)` function, or the `bioimageflow export-outputs` CLI.
Supported materialization modes are `pointer`, `symlink`, `copy`, and `hardlink`; `none` creates no `outputs/` projection and leaves only the canonical portable pointers under `views/`.
`pointer` creates portable `*.bioimageflow-link.json` files under `outputs/`; `symlink`, `copy`, and `hardlink` use the corresponding filesystem operations.
The canonical `cache/v1/`, `views/runs/`, and `views/latest/` layouts use record-relative paths.
The run-output hierarchy at `outputs/runs/<run-id>/nodes/<node-key>/outputs/` also uses record-relative paths.
The human-facing latest hierarchy uses node-relative paths: `assets/file.tiff` maps to `outputs/latest/<node-key>/file.tiff`, `assets/masks/nuclei/file.tiff` maps to `outputs/latest/<node-key>/masks/nuclei/file.tiff`, and a safe manifest path without a leading `assets/` maps in full beneath the node directory.
Scoped node paths form part of the node layer, and the complete mapped path set must be collision-free.
A latest node tree is fully built and validated in a temporary sibling before it is installed.
If materialization or installation fails, the currently published node tree stays usable or is restored; this is a failure-safety guarantee rather than a promise of filesystem-level atomic directory replacement.
Linked outputs refer to canonical cached files and should be treated as read-only, while copied outputs require additional storage.
Materialized files are disposable and are not canonical cache records.

Every materialized node output contains its declared assets plus the following data and explanation files:

```text
dataframe.parquet
dataframe.csv
dataframe.json
provenance.json
```

`dataframe.parquet` is the selected record's canonical table and follows the requested pointer, symlink, copy, or hardlink mode.
`dataframe.csv` and `dataframe.json` are derived readable exports written as regular files; the JSON representation uses an explicitly versioned split orientation.
For latest output views, owned-asset values in the readable table exports use the same simplified paths as the latest asset tree.
`provenance.json` is a self-contained explanation artifact assembled from the immutable record manifest and the run view.
It records the run and node identity, tool module/class/version, normalized parameters, environment and logical digests, cache-hit status, selected upstream result/record references and selectors, dataframe metadata, and declared outputs.
This intentionally overlaps `run.json`, node `result.json`, and the immutable record `manifest.json`: those files retain their canonical storage roles, while `provenance.json` makes a copied output understandable without navigating back into the cache.

The standalone copy API and CLI do not require reconstructing or loading the original workflow:

```python
from bioimageflow import export_outputs

export_outputs("./results", mode="copy", scope="latest")
```

An explicit external output root may be installed without reading from a disposable `outputs/` projection:

```python
export_outputs(
    "./results",
    destination="./shared-results",
    replace=False,
    mode="copy",
    scope="latest",
)
```

```bash
bioimageflow export-outputs ./results
bioimageflow export-outputs ./results --scope runs --run-id run_...
bioimageflow export-outputs ./results --destination ./shared-results --replace
```

The function and CLI default to `mode="copy"` and `scope="latest"`.
`Workflow.export_outputs(...)` defaults to `mode="symlink"`.
An explicit destination is a complete output root containing `latest/` and/or `runs/<run-id>/`.
It must be disjoint from source storage and is installed from a sibling staging tree.
Existing destinations require explicit replacement of the exact root admitted before materialization; a root substituted or created later is preserved and export refuses.
Installation uses exclusive publication even with replacement; an initially absent destination is never permission to replace a later owner.
An installation failure restores the admitted original only to an absent destination.
If a late owner prevents restoration, export preserves that owner and the recoverable original backup, reports the backup address with the failure, and cleans only its owned staging tree.
If deleting the superseded backup fails after installation, the new export remains installed and the same cleanup error reports its destination and the pending backup path and identity; a partially deleted backup is not promised to contain the complete original tree.
The `replace` flag is invalid without an explicit destination.

`run.json` records the effective injected backend and effective parallel or sequential scheduling policy.
The active `WorkflowExecutionContext` run ID is used consistently in attempt diagnostics, transient invocation diagnostics, guarded selection provenance, and run views, but never in result-key or record-ID material.

> outputs/latest contains the latest successful output independently for each node. Nodes may refer to different workflow executions after selected, failed, cancelled, or overlapping runs.

`Storage.probe_output_view_mode(mode)` tests a requested mode beneath the actual workflow storage root without changing cache selection or output state and returns an `OutputViewCapability` structured diagnostic.
The probe verifies readable file and directory symlinks, file hardlinks, copies, and portable pointers as appropriate.
Automatic disposable materialization failures are warnings and do not fail successful computation; explicit `Workflow.export_outputs(...)` calls remain strict.

`assets/` contains files that are part of a tool's declared `Outputs`.
Every manifest-owned asset declares `asset_type="file"` or `"directory"`.
Directory records use the canonical normalized, sorted recursive tree digest defined by the storage specification and reject symlinks, special files, traversal, normalized duplicates, and case-folding collisions.
`work/` is reserved for files that exist only to execute the tool: temporary images, implicit files created by external CLIs, unpacked models, and similar intermediates.
Files in `work/` are not part of the tool output contract, are not exposed as DataFrame outputs unless a tool explicitly returns and declares them, and are not included in result-key material or record identity unless they are promoted to declared assets during publication.
Resolved declared template outputs under `assets/` are promoted when they exist even if the tool returns zero dataframe rows, so per-object detectors can publish blank label images without fabricating object rows.
Declared `zero_row_scalar_outputs` values are promoted as manifest-only scalar metadata for input rows that produce no dataframe rows, so table-only detectors can record facts such as `spot_count=0` without fabricating object rows.

Package-local `data/` directories are read-only static resources shipped with the tool package. Tools must not generate or mutate files in package `data/` at runtime. If a static resource is missing in a development checkout and must be generated as a fallback, the tool generates it under a tool-named child of `ExecutionContext.work_dir`.

External command wrappers must avoid process-CWD pollution. If a row-level binary writes implicit files such as `LoG.tif`, the wrapper passes `cwd=context.row_dir` to `subprocess.run()` or equivalent. Batch-level wrappers use `cwd=context.batch_dir`. Shared generated runtime resources go under `context.work_dir`, preferably in a tool-named child directory. The engine does not change the process working directory globally.

`run_external_command_with_staged_output` admits an absent lexical final file before launching the synchronous child, requires a regular staged output through a held descriptor, and copies through a unique same-parent temporary file before atomic no-replace publication.
An existing or late-created final owner, including a broken symlink, is preserved; staged symlinks are refused and predictable temporary names do not carry ownership authority.
A nonzero `CompletedProcess` under `check=False` returns its diagnostics without publishing partial output.
An explicitly supplied environment's PATH selects the executable, including relative entries resolved against the requested child directory; a neighboring interpreter executable cannot override it.
Without an explicit environment and when PATH cannot resolve the command, the fallback uses the lexical directory beside `sys.executable`, preserving a symlinked environment interpreter rather than following it to a base installation.
Cleanup removes only captured owned paths and preserves the primary failure; pending cleanup paths and any already-published output are reported, with an attached retry owner when the exception permits it.
These guarantees cover the synchronous child and cooperating publication path, not arbitrary descendant processes or hostile external filesystem mutation.

Scientific image adapters preserve reader facts rather than infer color from a width of three or four.
Explicit scalar TIFF axes determine scalar photometric output; actual TIFF sample axes and compatible ImageIO color-mode/sample evidence remain usable, while matching partial axes retain their known dimensions.
`ReadImageMetadata.pixel_sizes` preserves the original OME numerical values and `pixel_size_units` separately reports X/Y/Z units without conversion: an explicit unit is preserved, a present size without a unit uses the OME default µm, and absent calibration reports `None` for both projections.
Phasor calibration uses the selected harmonic with the fundamental frequency; apparent lifetime conversion uses their product and reports nanosecond float32 values, retaining the fundamental frequency metadata and representing undefined results as NaN.
InstanSeg removes only selected-target wrapper dimensions, preserving singleton spatial axes, and its instance cache pairs the acquired model with its resolved source/device/content stamp; changed local model bytes replace the cached model, and emitted provenance describes the model used rather than a later unrelated selection.
Unavailable named-model content digests remain explicitly unknown rather than implying verified model bytes.
StarDist refuses invalid probability/NMS thresholds before acquiring a pretrained model.
Nagini surface publication admits the pinned numeric geometry conventions before writing output assets: object-indexed points/centers/control parameters, shared point values and facet indices, and aligned per-object curvature arrays; empty curvature retains its documented zero-object shapes and meaningful NaN curvature values remain permitted.
LapTrack validates the exact unique returned position set and unchanged object identity against facts captured before the tracker call, including when a tracker mutates its input frame; valid reordered results retain the original input order.
Direct Atlas calls own their preparation work/row directory through failure as well as execution; preparation cleanup preserves the primary failure, reports pending ownership and retains a retry handle when the exception permits it, without closing caller-owned execution directories.
Atlas reference generation uses the same staged-file publication authority under a captured lock; foreign temporary files and late reference owners are preserved, while lock-cleanup errors distinguish a retained lock from one already removed and report any reference already published.

The exhaustive storage contract is specified in [Output and Cache Storage Specification](reference/output_cache_storage.md).

---

## 8. Shared Memory Management

*Modules: `bioimageflow_core.shared_memory`, `bioimageflow_core.shm`, `bioimageflow_core.io`*

Shared arrays use one uniform numeric file-backed mmap design on supported Python versions and operating systems.
Allocation copies numeric data once into an owned NPY version-2 file; subsequent mapped reads expose zero-copy NumPy views.
No multiprocessing shared-memory segment, resource tracker, private unregister, Python-version fallback or automatic unlink policy participates in this contract.
This storage choice does not establish a latency improvement over ordinary files or certify every scientific tool.

### 8.1 Shared Memory Helpers

`SharedMemoryContext(root, max_bytes=None, max_header_bytes=10000)` creates the explicit controller owner.
Root and task namespace admission preserve preexisting directories, markers and foreign files; failure cleans only newly and exclusively owned admission artifacts and preserves the primary exception.
Nested `with owner:` and `owner.activate()` restore the enclosing active owner at each exit; lexical exit unbinds activation without requesting physical close.
A default byte budget captures available free space once; allocations across its child namespaces share this finite budget under public OS file locks.
`create_shared_output(data, name=None)` requires an active context, creates an allocation and yields its bound `SharedArray`; exiting the helper only unbinds lexical work and leaves backing intact.
`open_shared_array(ref)` and the SharedArray branch of `load_image()` use the reference's bound owner or an explicitly active borrowed context.
They validate the admitted directory identities, owner marker, bounded NPY header, dtype, exact shape and data size before mapping the same admitted file descriptor.
The mapping handoff synchronizes buffered descriptor state before native mmap may reposition its cursor, without reopening the admitted path.
If handoff or array construction fails after creating a mapping, cleanup closes only that new mapping and preserves the primary exception if cleanup also fails.
Object-containing dtypes are rejected before allocation or mapping; Path/str image reader dispatch and numeric dtype/shape are preserved.
Live arrays, sliced views and `numpy.asarray` views retain their mappings beyond context-manager exit.

```python
from bioimageflow_core import SharedMemoryContext
from bioimageflow_core.shm import create_shared_output, open_shared_array

owner = SharedMemoryContext("./shared-arrays", max_bytes=512 * 1024 * 1024)
with owner.activate(), create_shared_output(data) as reference:
    pass
with open_shared_array(reference) as array:
    view = array[1:]
status = owner.close()  # pending while array/view readers remain
```

### 8.2 Lifecycle

The controller precreates one task output namespace and grants access to explicitly bound inputs before dispatch.
The worker borrows those descriptors and has allocation/read access but no deletion ownership.
Direct processing uses the same admitted borrowed-context semantics; DataFrame execution and cache/return hydration allocate in separately owned groups.
The pure typed decoder never attaches or transfers ownership.
Accepted producer arrays are published once into independent sealed backing before scientific/cache acceptance; retained writable producer mappings cannot mutate that published value.
Already sealed pass-through values keep the same physical locator and exact original bound owner without another byte copy.
Cold own-candidate record admission can retain those same sealed allocations without an extra hydration allocation; temporary publication retentions and independent record/provider group leases preserve their exact ownership through selection and binding.
Mutable or unverified references use normal value acceptance and hydration, while warm lookup and public exact record reads continue to hydrate from validated durable assets.
Local per-group descriptor projections can be distinct Python objects while retaining identical resource identity; owner, lease and group bindings are excluded from equality, scientific cache identity and wire data.
A Workflow lazily retains its owner and may receive `shared_memory_context=` explicitly; a `WorkflowExecutionContext` can provide the same captured owner but cannot retarget an existing Workflow owner.
Temporary parent Workflows inherit that owner, and returned DataFrames keep it reachable through their references after Workflow collection.
Workflow execution, context-manager exit, result finalization, cache completion and engine cleanup never automatically close returned-array owners.

`owner.close()`, `owner.release(ref)` and `owner.status()` expose immutable `CleanupStatus(state, pending_readers, pending_grants, pending_files, errors, pending_leases)`.
Explicit close/release refuses new controller allocation/open; existing views and already admitted worker grants remain usable until they physically drain.
`WorkerGrant.drained()` is idempotent and is called only after local execution physically returns or the owning public worker pool successfully closes, never merely on a task's result/terminal status.
A failed/uncertain pool close retains the pool and grants for retry; cleanup remains pending and does not advertise reclaimed storage.
Windows deletion restrictions and mapped-handle/namespace errors remain pending with explicit errors until a later status/close retry succeeds.
Ordinary loss of the final returned reference to a group releases only that group’s exact allocation leases.
It never closes caller-provided owners or unrelated groups; retained descriptors and mapped views remain independent pins, and final-reader drain may finish a pending release.
Public-return hydration additionally assigns disposal of a newly SDK-created root to captured local group metadata, without a global registry or reference/group ownership cycle.
That root remains open until all its registered groups request disposal and pending scope admissions, foreign allocation leases, worker grants and unregistered allocation resources have settled; releasing one group keeps another same-root group's references open.
Once that fence permits the exact root's public close, retained mapped views keep cleanup pending until they drain.
Group `release()` and `status()`, or a retained SDK hydration scope's public `status()` and `close()`, retry captured pending cleanup, including namespace errors and interrupted cleanup callbacks.
Foreign resources may require their owner to settle them and an explicit public retry; disposing a result is not permission to close them.
Owned-root status accounts for its physical resources once, including pending namespace errors, rather than adding the same allocations to both lease and root totals.
Weak context bookkeeping never retains discarded result handles or frames.
Successful terminal finalization drops captured executable bindings and observer callbacks while preserving immutable outcome/status metadata and detached exact return routes/storage address for later export.
Automatic failure also releases the captured execution binding and becomes logically failed even when terminal persistence fails; `WorkflowExecutionContext.cleanup_errors` exposes immutable detached diagnostic history, while `cleanup_pending` reports outstanding owned persistence actions.
`retry_cleanup()` retries only those captured actions and clears each pending action only after its write succeeds; retained diagnostic history is separate from current cleanup status.
`cleanup_pending` covers registered persistence actions, not physical pool, reader or grant drain; failed engine-owned pool retirement is retried through the owning engine's `close()`.
Completed computation awaiting explicit deferred-success finalization retains its separate strict retry authority; this is distinct from a failed execution with pending cleanup.
No private tracker manipulation is used.

The public `result_groups(value)` discovers exact `ResultGroup` handles from actual returned SharedArray bindings, without using DataFrame attrs, a global registry or a moving latest-result pointer.
A caller-provided `WorkflowExecutionContext.result_groups` weakly observes that execution’s live groups; `Workflow.last_execution_context` is a context/status convenience, never the authority for a previously returned result.
Each handle captures provider/group identity and consumed association and exposes `release()`, `status()` and `released`.
A group contains allocation-lease metadata, not strong reference objects; returned reference descriptors pin the handle without an ownership cycle.
Group status counts each physical allocation once and each owner-wide physical grant once; grants conservatively retain allocations across that owner’s scopes.
Failed group admission cancels only its uncommitted retentions, preserving preexisting accepted backing rather than requesting its release.
Releasing one group refuses new opens/grants through its descriptors, while another group’s projection of the same allocation and existing views stay admitted.
Array-free values expose no shared-array group, and foreign/unaccepted group bindings refuse discovery.
Accepted or borrowed scientific input allocations are immutable; tools needing mutable work allocate independent outputs.
Normal success with discarded results has a bounded cleanup path as well as failed/rejected/unreturned work.
A reusable pool may retain physical grants, so idle or quota-pressure retirement must close the owning pool safely before reclaiming those groups, without invalidating live views or releasing unrelated allocations.
Finite quota admission refuses clearly if safe retirement cannot reclaim enough; lexical unbinding, task completion and Workflow collection are not permission to close an accepted owner.
Shared-array sealing and exact group leases are distinct from native ndarray acceptance in §8.3 and execution-owned DataFrame working inputs in §5.2; none of these contracts seals arbitrary Python objects or certifies every support/OS capability.
The public manager `retire_idle(env_name)` attempts physical close only for an idle selected pool; a close failure preserves its pool, task and grant ownership for retry.
Automatic quota-pressure pool scheduling and unrelated lifecycle obligations remain separate from explicit idle retirement.

Per-row execution publishes each validated callback return before the next row callback; a batch return is published once after its callback returns.
This value publication is nonterminal: it creates no per-callback result group and does not release task input retentions or physical worker grants; final correlated acceptance, result-group ownership and physical drain remain separate fences.

Physical worker drain releases its grant independently of controller result disposition.
Pending outputs remain until the controller accepts or rejects them, even if the pool has already closed.
After physical drain and controller disposition, unreturned or rejected task allocations are retired while accepted outputs remain.
Failed tasks and failed cache/return hydration request cleanup only for their new groups; bound inputs, unrelated allocations and durable assets remain untouched.
Cache records still persist numeric values as immutable `.npy` assets under `assets/shm/`; cache hydration creates a fresh owned group and retains references after Workflow exit.
Public return loaders accept `shared_memory_context=` or create an SDK owner retained by the returned references and their captured disposal metadata; whole-group hydration failure retires only newly created backing.
Ordinary caller-created or borrowed contexts retain their existing ownership contract and are never implicitly closed by a loaded group's disposal.
Supplying an already SDK-owned hydration scope preserves its existing captured root disposal boundary and confers no new deletion authority.
If child admission or hydration fails, that exact failure remains primary while cleanup independently attempts the admitted child and any newly created root.
When cleanup remains pending or is interrupted and the exception permits metadata attachment, the primary exception's immutable `result_cleanup_scopes` tuple retains its exact public retry handles and `result_cleanup_errors` tuple reports detached diagnostics, including on Python 3.10.
Retrying a retained scope's public `close()` or `status()` can complete SDK-owned root disposal; an independent standalone cleanup interruption is rethrown after the other captured cleanup callbacks have been attempted.
References are host-local and supported by local Wetlands processing; Parsl refuses them recursively in task arguments and result containers.
Physical resource release still requires the owning pool/controller fences; this contract is not a blanket fix for active-engine shutdown races or arbitrary process death.

---

### 8.3 Native NumPy Array Acceptance

Native numeric `numpy.ndarray` outputs remain plain ndarrays through local execution, cache publication and hydration; scalar conversion applies only to actual NumPy scalar values, never to an ndarray based on its element count.
Acceptance copies producer values once into independent immutable byte backing and reconstructs a read-only ndarray over those bytes.
Re-admitting an already accepted C-contiguous native value creates an independent view of its immutable backing without another data copy; strided views are normalized to C layout through acceptance.
Retained producer aliases cannot change accepted values, and an accepted array cannot regain writable access by changing its NumPy flags.
Shape, dtype, endianness and element values are preserved, including zero-dimensional, empty and noncontiguous arrays; strides and memory layout normalize to C order.
Object-containing dtypes and dtype metadata remain unsupported under the finite typed numeric grammar in §5.2.
Native-array cache assets use integrity-checked NPY data and explicit native-array representation metadata, preserving shape and dtype on hydration rather than returning a scalar or a SharedArray descriptor.
This native byte backing has ordinary NumPy base-object lifetime and exposes no shared-array result group or physical worker-grant ownership.
Existing accepted SharedArray pass-through retains its exact sealed locator and original owner without a pixel copy; native array acceptance does not replace that resource contract.
A tool needing mutable native work uses its execution-owned working values or an independent array copy.
These acceptance guarantees cover represented numeric values, not arbitrary Python objects, custom external resources or explicit exported hardlink/symlink aliases.

## 9. Error Handling

- **Binding errors** (`BindingError`): Raised at graph construction time when a required input field has no source (no column reference, no constant, no default). Lists the missing field and available sources.
- **Column not found** (`ColumnNotFoundError`): Raised at graph construction time when a column reference (`node["col"]` or node shorthand) refers to a column that does not exist in the upstream node's output schema. Includes available columns and close-match suggestions. For DataFrameTool upstreams without `Outputs`, this check is deferred to execution time.
- **Index alignment errors** (`IndexAlignmentError`): Raised at execution time when a ProcessingTool references columns from upstream nodes whose indices have no common lineage. The user must insert a merge DataFrameTool to combine the data explicitly.
- **Template errors**: Known invalid variables refuse at graph construction; deferred values and path/owner checks refuse before affected dispatch. `OutputPathCollisionError` identifies different file owners targeting one path; `OutputGroupDestinationMismatchError` identifies one owner resolving to several paths. Their public structured reports and bounded correction evidence preserve template expansion details without launching workers or mutating workflow templates.
- **Worker exceptions:** Remote exceptions are raised as `WorkerTaskError`; Parsl uses the public `ParslTaskError` subtype. Errors include scoped node, tool origin, route, task ID, invocation ID, optional cache attempt ID, row position/range, original type/message, and remote traceback when available.
- **DataFrameTool exceptions:** Exceptions raised in `merge_dataframes` or `transform` propagate directly since they run in the main process.
- **Disabled node errors** (`DisabledNodeError`): Raised at execution time when all requested target nodes are disabled or have disabled upstream dependencies. When only some targets are disabled in a multi-target `compute()` call, the disabled targets are silently omitted from the result dict.
- **Row-level failure:** When a single row fails in `process_row`, the entire node execution fails. The engine does not produce partial results.

Compilation assigns stable real-tool ordinals by deterministic topological order with scoped path as the ready-node tie breaker.
After observing a failure, the scheduler stops new task submission and drains already submitted work.
For worker task failures, it chooses the public primary failure among failures from tasks actually submitted, ordered by `(compiled node ordinal, first input position, task ID)`.
Completion timing does not choose the primary error among those submitted failures.
**Accepted target — S09:** Cleanup, callback and later secondary failures must not mask this admitted primary error; pending cleanup remains explicitly reportable.
Failed run or attempt terminal persistence preserves the original primary exception object and records its secondary failure separately rather than replacing that exception.
A ready node whose task was not submitted before stopping does not contribute a hypothetical failure; the scheduler does not launch additional work solely to obtain an earlier-ordered error.
For example, if only node `second` was submitted before it failed, that failure is reported; if both `first` and `second` were submitted and failed, `first` is primary according to their compiled order regardless of which failure completed first.

---

## 10. Resource Constraints

Processing tools declare minimum worker requirements through `ResourceSpec`.
Each `ProcessingTool` node may independently add public `NodeResourceOverrides`.
`DataFrameTool` and workflow-boundary nodes do not expose worker overrides.

```python
@dataclass(frozen=True)
class ResourceSpec:
    cpu: int = 1                    # Number of CPUs required
    gpu: int = 0                    # Number of GPUs required
    gpu_memory: str | None = None   # e.g., "8GB"
    max_concurrent: int = 0         # Max parallel rows (0 = unlimited)
    memory: str | None = None       # e.g., "16GB"

class MyGPUTool(ProcessingTool):
    # Partial declaration; the environment, IOModel classes, and method are omitted.
    row_consumption = RowConsumption.MAPPED
    resources = ResourceSpec(gpu=1, max_concurrent=4)
    ...

node = MyGPUTool()(name="segment")
node.set_resource_overrides(
    NodeResourceOverrides(gpu=2, memory="32GB", max_concurrent=2)
)
```

- A missing override field inherits the declaration.
- CPU, GPU, memory, and GPU-memory overrides are requirements and may not fall below the declaration.
- A non-zero `max_concurrent` override may lower but may not raise a non-zero declared cap. Zero means unlimited only when the declaration permits unlimited execution.
- `Node.effective_resources` and `effective_node_resources(node)` return the validated merged `ResourceSpec`.
- `ResourceSpec.max_concurrent` bounds both local worker submission and Parsl submission. Direct execution remains sequential within a node.
- Parsl validates each request against an explicitly attested executor slot and uses `max_concurrent` with `ParslTaskPolicy.max_in_flight` to bound unfinished submissions.
- Scoped-node routes, environment-identity routes, or one unique compatible binding select the executor; there is no implicit default, GPU, or environment-name route.
- Tools without an explicit declaration inherit `ResourceSpec()` defaults: one CPU, zero GPUs, no memory floors, and unlimited node concurrency.
- Overrides round-trip recursively in graph serialization and archives, belong to the node instance rather than the tool class, and do not affect result/cache keys.

`ResourceSpec` lives in `bioimageflow_core.environment` alongside `EnvironmentSpec`.

The local backend selects the environment pool size from `wf.get_environment(tool).max_workers` when non-zero and otherwise from `Workflow.max_workers`.
BioImageFlow does not assign environment variables such as `CUDA_VISIBLE_DEVICES` independently to workers in the same local pool, so device visibility is configured by the environment or external runtime.

---

## 11. Logging

Logging is observational and scoped to actual execution identity; it cannot change cache selection, scientific values or primary failure.


BioImageFlow uses Python's standard `logging` module with node-specific logger names. Engine and workflow construction do not attach console handlers; console logging is an explicit host/application concern.

```python
import logging
import bioimageflow

bioimageflow.configure_logging()

# Framework-level logger
logger = logging.getLogger("bioimageflow")

# Per-node loggers (created by the engine during execution)
node_logger = logging.getLogger(f"bioimageflow.node.{node_name}")
```

- `bioimageflow.configure_logging()` sets the BioImageFlow logger level to `INFO` by default and routes emitted `DEBUG`/`INFO` records to stdout and `WARNING`+ records to stderr using BioImageFlow-owned split stream handlers. Pass `level=logging.DEBUG` to emit debug records.
- `bioimageflow.configure_logging()` delegates Wetlands console setup to `wetlands.logger.enable_console_logging`; Wetlands 2 worker stdout and stderr are forwarded through its logging channel.
- BioImageFlow does not own Wetlands file logging. Wetlands file logs remain the responsibility of the Wetlands `EnvironmentManager`.
- A `JsonFormatter` is available for machine-readable output (structured event logging).
- Wetlands worker logs may be forwarded through its communication channel.
- Parsl task stdout/stderr is exposed only when the backend explicitly redirects it to unique diagnostics outside immutable records.
- Log levels follow standard Python conventions: `DEBUG` for per-row details, `INFO` for node lifecycle events, `WARNING` for compatibility warnings (e.g., unverified type constraints), `ERROR` for failures.

---

## 12. Parallelism

- **Direct backend (`engine="direct"`):** Runs `ProcessingTool` methods in the orchestrator process. This backend is for deterministic tests.
- **Wetlands backend (`engine="wetlands"`):** Dispatches `ProcessingTool` work to Wetlands worker environments. Within each node, `process_row` calls are dispatched via Wetlands task APIs. When the effective `max_workers > 1`, rows may run in parallel across worker processes. When `max_workers == 1` (default), rows run sequentially within that environment.
- **Parsl backend (`engine="parsl"`):** Dispatches `ProcessingTool` task envelopes to explicitly routed and preflighted Parsl executors. Submission is bounded and collection is deterministic.
- **Parallel scheduling (`execution="parallel"`):** Independent ready nodes may execute concurrently. `DataFrameTool` nodes still run on the main thread with coordination because they operate on DataFrames in the orchestrator process and may not be thread-safe.
- **Sequential scheduling (`execution="sequential"`):** Forces single-node-at-a-time execution for debugging and deterministic reproduction.

The choice of backend and scheduling policy is transparent to tool authors.
Direct, Wetlands, and Parsl execute the same `ProcessingTool` methods and share output, cache, progress, and failure semantics.

---

## 13. Cancellation

Workflow execution is scoped by a runtime-only `WorkflowExecutionContext`.

```python
class WorkflowExecutionContext:
    run_id: str | None
    defer_success_finalization: bool

    @property
    def cancel_requested(self) -> bool: ...

    def request_cancel(self) -> None: ...
    def finalize_success(self) -> None: ...
    def finalize_failure(self, error: BaseException) -> None: ...
```

`compute(..., run_context=context)` and `compute_steps(..., run_context=context)` use the supplied context.
When omitted, each public call creates a fresh context and run ID.
The exact context propagates through synthetic root wrappers and recursive execution.
One `Workflow` permits one active public execution; overlap fails before compilation, run-view mutation, cache lookup, or resource startup.
A supplied context preserves a cancellation request made before startup.
Finalization is idempotently bound to one execution.
`defer_success_finalization=True` leaves successful execution non-terminal for the submitted launcher, while failure and cancellation finalize immediately; invalid or mismatched finalization raises `RuntimeError`.
The attached context's `terminal_status` is `succeeded` or `failed`; failure and cancellation both finalize it as `failed`, while persisted run and attempt metadata distinguish `cancelled` and `cancel_requested` remains an independent request signal.

```python
import threading

wf = Workflow(storage_path="./results", on_progress=my_callback)
# ... build graph ...

thread = threading.Thread(target=lambda: wf.compute(target_node))
thread.start()

# Later, from the main thread or a GUI button:
wf.cancel()
thread.join()
```

**Cancellation semantics:**

1. `Workflow.cancel()` signals only the active context; calling it while idle has no effect on a later execution.
2. A supplied context may already be cancelled before startup, and that state is not cleared.
3. The scheduler stops submitting new nodes and row tasks.
4. Each backend requests cancellation of its unfinished submitted work.
5. Late results are ignored for construction and publication.
6. Every submitted task and possible writer is drained before return, engine reuse, or owned-resource cleanup.
7. An incomplete attempt or transient invocation is never selected or exposed through views.
8. Records selected by completed nodes remain valid.
9. A running `DataFrameTool` is not interruptible; cancellation is observed after it returns or raises.
10. The engine emits `cancelled` progress and raises `WorkflowCancelledError`.

Wetlands may additionally expose cooperative worker cancellation to tool code.
Parsl does not support worker-side cooperative cancellation.
Wetlands dispatch registers a cancellation observer before submitting row or batch work, so `Workflow.cancel()` calls `cancel()` on every unfinished task even while the orchestrator is blocked in `task.wait_for()`.
Registration is linearized with cancellation: a task returned by a submission that raced with cancellation is immediately cancelled and drained.
Dispatch does not submit another row window after cancellation, does not decode results after cancellation wins, and waits for every submitted task to reach a terminal state without treating a cleanup timeout as success.

```python
# Partial cancellation-method sketch; add an environment and IOModel declarations.
class MyTool(ProcessingTool):
    row_consumption = RowConsumption.MAPPED
    def process_row(self, arguments: Arguments, *, task=None) -> Outputs:
        for i in range(1000):
            if task and task.cancel_requested:
                task.cancel()  # acknowledge — return value is irrelevant
                return
            do_work(i)
        return self.Outputs(...)
```

Because `compute_steps()` has a lazy body, it reserves or attaches its execution context at the public call boundary.
Exhausting or explicitly closing the iterator detaches the context and applies cleanup after drain.

---

## Import Cheat Sheet

This is a curated public import guide, not an `undoc-members` support promise.
Supported external-command helpers require explicit declaration of return/error/cancellation/working-directory semantics; no new helper signature is introduced by S.

```python
# === bioimageflow-core (available in all environments) ===
from bioimageflow_core import (
    # Types
    Semantic, Layout, ImageSpec, SharedArray, ImageShared,
    ViewerSpec, NapariRequirement, PackageRequirement,
    SCALAR_IMAGE_SEMANTICS, check_compatibility,
    # Environment
    EnvironmentSpec, GENERAL_ENV, ResourceSpec,
    # Tool
    BaseTool, ProcessingTool, RowConsumption, IOModel, Category, GUIMeta,
    # Arguments
    Arguments,
    # Strict remote-processing protocol and origins
    ProcessingTask, RowInvocation,
    ProcessingTaskResult, ConsumedRow, OutputGroup,
    InstalledModuleOrigin, VersionedModuleOrigin,
    SharedModuleOrigin, SourceFileOrigin, ArchiveModuleOrigin,
    PrimaryContentProof,
)
from bioimageflow_core.io import load_image, save_image
from bioimageflow_core.shm import create_shared_output, open_shared_array
from bioimageflow_common_tools import InnerJoin, CrossJoin, JoinOnColumn, Concat, Collect

# === bioimageflow (main process only) ===
from bioimageflow import (
    DataFrameTool, Passthrough,
    Workflow, OutputView,
    DefaultEngine, SequentialEngine, ParslEngine,
    ResourceLifetime, WorkflowExecutionContext, ExecutionProviderOutcome,
    WetlandsEnvManager,
    ParslTaskPolicy, WorkerSlotCapacity, ExecutorCapabilities,
    WorkerEnvironmentAttestation, ExecutorBinding,
    ParslTaskError, WorkflowCancelledError,
    # Submitted and remote Parsl execution
    ParslConfigRef, OrchestratorLaunchConfig, PSIJLaunchConfig,
    SSHSubmissionTransport, LocalUpload,
    WorkflowRun, RemoteWorkflowRun, submit_workflow,
    # Managed cluster interface (detailed contract linked from §1.1.1)
    RemoteCluster, ClusterEnvironment, ParslConfiguration, SchedulerJob, SetupScript,
    RunRetryPlan, RecomputeRequest, RetryInvalidation,
    BackendNotSupportedError, PSIJSubmissionUncertainError,
    WorkflowRunFailedError, WorkflowRunLostError,
    WorkflowRunNotReadyError, WorkflowRunResultUnavailableError,
    WorkflowRunRetryError, WorkflowResultExportError,
    WorkflowResultDestinationError, WorkflowResultIntegrityError,
    SSHTransportError,
    LauncherError, LauncherProtocolError, LauncherStateConflictError,
    WorkflowNode,
    # Versioned tool loading and PEP 723 support
    load_versioned_package, unload_versioned_package, get_tool_package_info,
    require_tool_packages,
    # GUI / platform integration
    WorkflowSession,
    ToolRegistry, ToolMetadata,
    # Pre-execution planning
    NodePlan, NodePlanStatus, NodeStep,
    DisabledNodeError, CycleInWorkflowError,
    # Validation surface
    ValidationError, ValidationErrorKind,
    validate_parameters, check_type_compat,
    serialize_image_spec, serialize_constant, deserialize_constant,
    serialize_input_schema, serialize_output_schema, SchemaSerializationError,
    get_inputs_schema,
)
from bioimageflow.node import Node, ColumnRef
from bioimageflow.tool_loader import resolve_tool_class
```

---

## 14. Unified Recursive Workflows

There is one workflow definition type at every nesting level: `Workflow`.
Calling a workflow inside an active, distinct parent captures an independent structural snapshot and returns a public `WorkflowNode`.
Factories in reusable Python modules export the exact symbol `build_workflow(*, storage_path)` and return a fresh `Workflow`.
They may provide a file-local default such as `Path(__file__).resolve().parent / "results"` for direct standalone use.

### 14.1 Interface construction

`Workflow.input(name, annotation=None, *, kind="field", default=MISSING, id=None)` declares a stable input port and returns a symbolic reference owned by that workflow.
Field inputs target named tool fields or child-workflow field ports.
DataFrame inputs target positional `DataFrameTool` inputs or child-workflow DataFrame ports.
A symbolic input can fan out to multiple compatible targets, but cannot be used outside its active owner.

`Workflow.output(name, source, *, id=None)` publishes an internal `ColumnRef`.
Its annotation and detached schema come from the accepted source declaration, including a known port within a partially dynamic source or an already materialized child workflow output.
Only a genuinely unresolved dynamic output remains unknown; an absent declared source port is an error.
Interface names are unique across inputs and outputs, while IDs are immutable wire identities.
The name `name` is reserved for invocation node naming and cannot be an input name.

### 14.2 Invocation and execution

`workflow(name=None, **bindings)` validates names and kinds, snapshots the definition, registers one `WorkflowNode` in the parent, and never executes a factory.
`workflow_node.workflow` is the editable definition for that invocation; editing it does not affect its source or siblings.
Its omitted defaults and per-environment configuration are captured when it is invoked; every later execution admission captures that instance's effective bindings/configuration again, before effects.
`workflow_node["output_name"]` resolves the name to the stable output-port ID.

Root values use `workflow.compute(inputs={...})`.
Field inputs receive ordinary values at root and constants or `ColumnRef` values when nested.
DataFrame inputs receive complete DataFrames at root and upstream nodes when nested.
Explicit values override interface defaults, which override local tool defaults.

The compiler recursively expands workflow nodes into scoped executable paths such as `outer/inner/tool`.
Parallel branch workers preserve those scoped paths when recording node results and execution outcomes.
It assigns stable real-tool ordinals by deterministic topological order with scoped path as the ready-node tie breaker.
Every enabled internal terminal is a completion dependency, including detached branches.
Published output dependencies contribute values and provider/selector recipes that resolve selected real-provider records at runtime; completion-only dependencies do not change unrelated downstream identity.
A zero-output workflow executes its terminals and returns a zero-row, zero-column DataFrame.
`compute_steps()` yields real tool steps only; `plan()` additionally reports aggregate workflow-node entries.

### 14.3 Strict recursive graph and archive formats

`Workflow.to_dict()` emits the current strict graph grammar, `schema_version: 2`.
Public graph import uses this one current recursive grammar, independently of archive-envelope and Core task/result versions.
Whole-graph admission captures the manifest and validates all nested record shapes, strict constant envelopes, unique endpoint ownership and edge-versus-constant conflicts before executable tool resolution or materialization.
Source/archive executable admission and outer ZIP destination publication remain separately owned contracts; graph admission does not certify those later effects.
A recursive node has `"type": "workflow"`, an inline `workflow` graph, and constant `bindings` keyed by stable child-input IDs.
Tool nodes use `"type": "tool"`.
Edges have explicit `"column"` or `"dataframe"` variants and stable IDs.
Version 2 adds only portable `viewer_additions` on tool/workflow nodes and `viewer_addition` on public workflow outputs.
An omitted or null public-output `schema` infers the same source declaration as imperative `Workflow.output`, after child interfaces have materialized, preserving downstream type and image compatibility checks.
A non-null carried schema remains the explicit interface authority, even when it differs from the source declaration; source endpoint validation still applies.
Unknown variants, extra fields, unsupported schemas, malformed endpoints, duplicate IDs, and unversioned graphs are errors.

`PackageRequirement` preserves an author's Python distribution spelling, exposes its PEP 503 `normalized_name`, and validates its optional PEP 440 `version` constraint.
`NapariRequirement` contains required and recommended package lists, an optional PEP 440 `napari_version`, and an optional opaque `reader_id`.
Python constructors accept package strings and `PackageRequirement` objects as authoring shorthand.
Portable `required_packages` and `recommended_packages` fields are actual lists of strict package-requirement objects; strings, Python requirement instances and tuples are not wire forms.
`ViewerSpec(napari=...)` attaches this metadata to one `Outputs` annotation without importing napari or performing manifest discovery.
Per-node and public-output additions combine additively with tool declarations, and published outputs inherit resolved requirements recursively.
Viewer requirements are distinct from processing dependencies, environment recipes, resource requirements, and every computation/cache identity.

The portable archive envelope is separate from the graph:

```json
{
  "archive_version": 2,
  "workflow": {"schema_version": 2, "...": "..."},
  "custom_sources": [],
  "viewing_requirements": {
    "schema": "bioimageflow.viewing_requirements.v1",
    "complete": true,
    "outputs": {}
  }
}
```

The source table is collected once across the recursive graph.
Before creating custom-source staging files or importing embedded Python, public archive loaders capture and validate the complete source table, including unique safe single-component IDs, contained single-file names and relative bundle paths, and computed content hashes with supplied hashes verified under the existing contract.
Portable source paths reject colon, backslash and Windows reserved device components even on POSIX hosts.
Staging consumes captured immutable bytes and paths; invalid later records cannot cause earlier custom sources to execute or partially stage.
Executable namespaces for both single-file sources and package bundles distinguish captured content as well as logical source ID, so a later different body under the same ID cannot replace the authority of a retained earlier definition.
Direct and managed execution of a captured custom source use that source's admitted content authority; mutable runtime module paths or a newer same-ID source are not its executable identity.
Direct tools also retain the actual supported callback authority described in Section 5.2: row and batch for ProcessingTool, merge and transform for DataFrameTool, including represented inherited callbacks outside the selected source file.
Managed archive execution carries the represented primary-content proof from Section 5.2, including inherited executable owner members; source-table containment and declaration parity alone are not its resident executable attestation.
Safe nested helper modules and assets, Unicode and hyphenated IDs, existing filename/root-package defaults, and ordered bundle hashing remain supported.
Embedded Python remains trusted executable code; contained staging is not a Python sandbox.
Outer archive entry admission checks the complete member set and workflow JSON/envelope before extraction; malformed later entries cannot leave earlier extracted files.
Persistent destination publication follows the exclusive owned-staging contract in §4.3 and does not follow preexisting destination ancestors supplied by an occupied extraction tree.
Graph-level external path references retain their existing reference semantics; they are not archive extraction destinations.
Captured source roots stay valid for all live compiled owners and relative helper/asset reads; eager staging deletion is not permitted merely because initial import finished.
Tool records refer to it through `source_module`, so equal class names from different source IDs cannot shadow one another.
The viewing-requirement manifest is a derived export snapshot keyed by scoped output identity and can be inspected before tool dependencies load; known/unknown entries prevent missing metadata from being represented as an empty successful declaration.
Partial materialization represents every missing expected node at every recursive depth with an unknown scoped `tool-output/*` entry, while retaining known siblings and accepted published-output viewer requirements.
The manifest captures its entries independently of the constructor mapping; each `outputs` or `to_dict()` projection is detached, so caller edits cannot change held entries or completeness.
Manifest completeness is boolean, and each entry carries a `ViewerSpec` or `None`; a known entry with no additional viewer requirements remains valid.
`Workflow.to_archive_dict()` and ZIP export produce this artifact form, while `Workflow.to_dict()` remains the editable graph boundary.
JSON export likewise remains an editable graph when no custom sources exist and becomes an artifact envelope when embedded custom sources require one.
**Accepted target — S01:** Archive import uses the one current strict envelope and refuses unsupported schemas or undeclared fields; historical conversion is not a current feature requirement.
Exports never include local viewer environments, selections, paths, discovery/enabled state, credentials, executable install commands, or process state.
Export serializes the already-materialized graph and never calls a factory again.
Requested JSON and ZIP definition exports serialize into unique sibling temporary files and completely close them before atomically replacing the requested file.
A failure before publication preserves the previous requested artifact bytes and propagates the original exception; cleanup is restricted to the owned temporary file.

### 14.4 Trusted Python loading

`Workflow.from_python(path_or_module, storage_path=...)` loads the exact `build_workflow` symbol and calls it once as `build_workflow(storage_path=storage_path)`.
The return value must be a standalone `Workflow`.
File-based loading captures local Python sources before import, materializes them in a fresh import context, and captures custom-source records before that context is released.
Repeated calls therefore observe changes to the entry module or local helpers without stale `sys.modules` state.

The normative host-facing grammar, identifiers, status rules, and golden fixtures are specified in [Unified workflow contract](reference/unified_workflow_contract.md).

## Appendix A: Wetlands API

BioImageFlow requires Wetlands `>=2.6.1,<3`.
Wetlands separates manager construction, observable provisioning, managed environments, worker pools, and execution tasks.
BioImageFlow uses its public top-level imports only.

### A.1 Environment Manager

```python
from wetlands import EnvironmentManager

manager = EnvironmentManager(
    root="wetlands/",
    pixi_executable="path/to/pixi",  # optional
)
```

Manager construction stores configuration and does not provision an environment.
`configure_wetlands(root=..., pixi_executable=..., network=..., termination_grace=...)` exposes the corresponding BioImageFlow configuration.

### A.2 Provision an Environment

```python
from wetlands import EnvironmentSpec

spec = EnvironmentSpec(
    python="3.12.*",
    conda=("cellpose==3.1.0",),
    pypi=("bioimageflow-core>=0.6.0,<0.7",),
)
environment = manager.provision("cellpose_env", spec).wait_for()
```

BioImageFlow translates its own immutable environment declaration into this Wetlands 2 value and includes its authoritative `bioimageflow-core` dependency.
Provisioning is lazy on the first uncached node that needs the environment unless an application explicitly inspects and warms a managed processing environment.
Provisioning uses `wait_for()` for its stored result or failure.
`wait_for_completion()` observes public operation completion independently of that stored outcome; neither method alone proves physical pool retirement.

### A.3 Start a Worker Pool

```python
pool = environment.start(workers=4, worker_timeout=300)
```

The returned `WorkerPool` owns its workers and is closed during the selected BioImageFlow resource lifetime.

### A.4 Task-Based Execution

```python
task = pool.submit_import(
    "bioimageflow_core.worker:execute_processing_task",
    args=(request,),
)
result = task.wait_for()
```

BioImageFlow observes public `ExecutionEvent`, `ExecutionEventKind`, `ExecutionState`, and structured `ExecutionFailure` values.
Worker exceptions are converted to `WorkerTaskError` and then to the `NodeFailureDiagnostic` shared by all execution engines.

### A.5 Progress Reporting and Cancellation (Worker Side)

The BioImageFlow worker entry point remains responsible for its portable task context.
Wetlands task event listeners are adapted to public `ProgressEvent` callbacks.
Cancellation requests stop new work, cancel outstanding Wetlands tasks where supported, and drain terminal task states.

### A.6 Cleanup

```python
pool.close()
```

A successful public pool close is the physical grant-retirement fence.
Strict selected recreation retains pool/cache/grant ownership after close failure for explicit retry.
The adapter's `stop()` is explicitly best-effort; `shutdown_all()` reports ordinary close or grant-retirement failures after attempting its captured pools and retains their ownership for retry.
Neither a logical outcome nor an interrupted or failed shutdown certifies physical cleanup; composing cleanup with a scientific failure preserves the original primary exception.
BioImageFlow never uses Wetlands private environment storage or transport internals.

#### Retained-side keyed joins for collective outputs

`JoinOnColumn` explicitly combines independent aggregate and observation tables by their declared key.
Left/right/outer joins mark fields from the optional side nullable while preserving requiredness and image/GUI metadata; integral values use matching signed or unsigned nullable storage rather than conversion through floating point.
The cell-lineage example retains rendered images on the left and joins actual tracks by `source_label_image`; an empty track table yields an image row with missing track fields, never a fabricated track identity.
A genuine constant auxiliary label image remains available in collective `batch_arguments` when the observation batch is empty.
Dataframe publication admits the complete row relation and exact output-index membership before any attempt or staging write.
