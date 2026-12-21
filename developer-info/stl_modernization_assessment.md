# Assessment: Replacing ALARA's Bespoke Data Structures with the C++ Standard Library

*Scope:* `src/` and `src/DataLib/` (~24k lines of C++). Build is CMake with `CMAKE_CXX_STANDARD 11`.
*Method:* static inventory of the containers, a build with gcc 13.3 (Ubuntu 24.04), runs of the
`sample/` regression suite, and a run of the suite under AddressSanitizer/UBSan.

## 1. Summary

The original solver (`src/*.C`, from about 1998–2003) is written in pre-STL style. It uses
**~25 intrusive singly-linked lists**, **~280 raw `new[]` against ~140 `delete[]`**, a hand-written
LRU cache, hand-grown arrays and **~90 `char*` string parameters and members** in headers.
The newer FEIND/DataLib code (`DataLib/*.cpp`) already uses `std::vector`, `std::map` and
`std::string` well, and a few STL typedefs (`DataCache`, `VectorCache`, `filenameList`) are already in use.

Replacement is **feasible and worth doing**, mainly for correctness and maintainability, not speed.
The sanitizer run already finds memory and undefined-behavior bugs that come straight from manual
memory management (§3). The main risk is not the STL. It is that **the regression safety net is
currently not usable** (§4). Fix that first.

Recommended order: (0) regression harness → (1) strings → (2) owning arrays → (3) lookup lists →
(4) input-object lists → (5) caches → (6) chain/tree hot path last, and only if profiling allows.

## 2. Inventory of bespoke structures

### 2a. Intrusive linked lists (the `Foo* next` pattern)

The code uses the `->next` pattern 227 times. Most lists use a **dummy head node**: the head is
built with default arguments, and code skips it with idioms like `while (rootList->kza == 0)`.
Destructors free the list with **recursive `delete next;`**, so stack depth grows with list
length. That is a real risk for `Volume` lists in fine-mesh problems.

| Class (file) | What it is | How it is used | Suggested STL replacement | Effort |
|---|---|---|---|---|
| `Mixture`, `Flux`, `Schedule`, `History`, `Component`, `Loading`, `Dimension`, `Zone`, `CoolingTime`, `Norm`, `OutputFormat`, `PulseLevel`, `ScheduleItem` | Input objects parsed from the input file | Append-only, then iterate. Lookup by name with linear `find(char*)` | `std::vector<std::unique_ptr<T>>`. Name lookup through a `std::map<std::string,T*>` index, or keep the linear scan (lists are short) | Low–Med each. Mostly mechanical, but `Input.C` holds `xxxListHead`/`xxxList` pairs for all of them |
| `Volume` (`next`, `mixNext`) | One per spatial interval. **Member of two lists at once** (global list and per-mixture list) | Iterate | Global `std::vector<std::unique_ptr<Volume>>` owns them. `Mixture` holds `std::vector<Volume*>` | Med |
| `Root` (+ `Root::MixCompRef`) | Unique root isotopes, each with a (mixture, component) reference list | `find(kza)` is a **linear scan**. `merge()` is **O(n·m)** | `std::map<int, Root>` (keeps the sorted-by-kza order the output relies on). `MixCompRef` → `std::vector<MixCompRef>` | Med. Clear algorithmic win |
| `Result` / `ResultList` | Per-interval number densities keyed by kza | Sorted insert by linear walk (`Result::find`) | `std::map<int, std::vector<double>>` | Med. Touches output, dump and post-processing |
| `VolFlux` | Flux per volume, with an embedded `RateCache` | Iterate in parallel with flux list | `std::vector<VolFlux>` | Med |
| `Input::istreamStack` | Stack of included input files | push/pop | `std::stack<std::unique_ptr<std::istream>>` | Low |
| `ADJLib::ParItem/DaugItem` | Adjoint library build lists | Append, iterate | `std::vector` | Low |
| `TreeInfo`/`Node` (`next`/`prev`) | Depth-first chain stack. `Node` is both data and stack frame | Push/pop on every chain step (**hot loop**) | `std::vector<std::unique_ptr<Node>>` or leave as is | High. Performance-sensitive and tightly coupled to `Chain` |

### 2b. Hand-managed dynamic arrays

| Location | Current | Replacement |
|---|---|---|
| `Matrix` (`double* data`, `size`, hand-written copy and assign) | Rule-of-three by hand | `std::vector<double>`. The copy constructor, assignment and destructor all go away |
| `Chain` (`rates`, `loopRank`, `P`, `d`, `L`, `l`, `colRates`, `expandRates()` doubling and halving) | Hand-grown arrays | `std::vector` with `resize()`. Keep `reserve` to match current growth if needed |
| `NuclearData` (`relations`, `emitted`, `single`, `paths`, `P`, `D`) | `int*`, `char**`, `double**` | `std::vector<int>`, `std::vector<std::string>`, `std::vector<std::vector<double>>` (or a flat vector plus stride if the hot loop needs contiguity) |
| `PulseHistory` (`nPulse`, `td`, `Matrix* D`), `calcSchedule::subSched`, `topSchedule` (`coolingTime`, `coolD`) | Raw arrays | `std::vector` |
| `Volume`/`Mixture`/`Loading` (`total`, `outputList`, `adjConv`, `gammaAttenCoef`) | Raw arrays | `std::vector` |
| `ALARALib::LibIdx` (`kza`, `offset` with hand-written binary search) | Raw arrays | `std::vector` + `std::lower_bound`, or `std::map<int,long>` |
| `VectorCache`/`TempLibType` (`std::map<int,double*>`) | STL map that **owns raw arrays** | `std::map<int, std::vector<double>>` |

### 2c. `RateCache` (hand-written LRU)

`RateCache` is a fixed array of 64 `CacheListPtr` entries, kept sorted with a **bubble sort** and
searched by binary search. A doubly-linked `CacheData` list tracks recency. The standard pattern
is `std::list<Entry>` + `std::unordered_map<int, std::list<Entry>::iterator>`, about 40 lines
in place of about 200. This is in the flux/rate path, so benchmark it, but the STL version
should be no slower.

### 2d. Strings

There are about 90 `char*` members and parameters, 195 `str*` calls, 38 `sprintf` calls and 9
`malloc`/`free` path buffers (`searchPath`), and `std::set<char*,compare>` (`filenameList`).
Moving to `std::string` removes a whole class of bug. A live example is in §3.

## 3. Defects found during the assessment (evidence for the value of the change)

Items 1–4 and 7 are fixed on branch `claude/kind-dirac-j6ba71`; item 5 is benign and item 6 remains.

1. **`isoName()` (`src/output.C`) passes the same buffer as `sprintf` destination and `%s`
   source.** That is undefined behavior. With gcc 13 / glibc on Ubuntu 24.04, **every isotope name loses its
   element symbol** (`h-1` prints as `-1`) in `.out`, `.tree` and `.photonSrc` files. CI does
   not catch this because it only runs `alara -V`. A one-line fix (temporary `char sym[3]`)
   repairs it. `std::string` would have prevented it.
2. **`ALARALib::LibIdx::~LibIdx()` uses `delete` on `new[]` arrays.** ASan reports
   alloc-dealloc-mismatch and aborts 3 sample runs.
3. **`Mixture::setGammaAttenCoef()` (`Mixture.C:745`) uses `delete` on a `new[]` array.**
4. **`GammaSrc::integrate_energy` is read uninitialized** (`GammaSrc.C:617`, UBSan: "load of
   value 190, which is not a valid value for type 'bool'"). One constructor path never sets it.
   This can change photon-source results.
5. `ALARALib.C:369–378` passes null pointers to `fwrite` when counts are zero. Minor UB.
6. Memory leaks are reported in 8 of 13 samples (small, 0.5–2.6 KB).
7. Once 2–4 were fixed, the sanitizer got further and found two more mismatches:
   `GammaSrc::~GammaSrc()` uses `delete` on `grpBnds` (`new[]`), and `Volume::deinit()`
   uses `delete` on `adjConv` (`new[]`).

With these fixes, every sample runs clean under ASan/UBSan except the benign item 5.
`Volume`'s copy constructor and assignment still copy owning pointers shallowly
(`intervalptr`, `adjConv`). That is a latent double-free which `std::vector` members would remove.

Items 2–4 are exactly what `std::vector` and member initializers make impossible.

## 4. Regression safety net: current state (blocking issue)

`sample/run_samples.sh` + `diff_output.sh` with 13 inputs and reference outputs exist, but:

* CI (`.github/workflows/ci.yml`) **only builds and runs `alara -V`**. It never runs the samples.
* On gcc 13.3, even with defect #1 fixed, **10 of 13 samples differ from `output_ref/`**:
  * last-digit floating-point differences (e.g. `h-3` activities, `be-11` photon source)
  * different chain node counts and **different sibling order in `.tree` files** (samples 2,
    5, 7, 8, 10–12)
  * `sample6` binary offsets shifted by 704 bytes (probably path- or header-dependent)
* Output **is deterministic** run-to-run on one toolchain (verified), so a locally generated
  golden baseline is usable.

The references were probably generated on a different platform or compiler. Fixing defects
#1–4 and #7 restores the isotope names, but the numeric, node-count and ordering differences
stay exactly the same. They are **not** caused by those defects. They may be compiler or
floating-point differences, or tie-breaking in a comparison, and they still need investigating. Either way,
**a refactor cannot be validated against `output_ref/` as it stands.**

## 5. Recommended plan

**Phase 0: Safety net (do first, about 1–2 days).**
- Fix defects §3.1–3.4 and §3.7 (done on this branch), investigate the remaining reference diffs, then regenerate `output_ref/` on a pinned toolchain
  (e.g. the CI image).
- Add a `ctest` target that runs `sample/` and compares with a **numeric-tolerance diff**
  (e.g. relative 1e-6). Tree files need exact or order-normalized comparison.
- Run the samples in CI, plus a nightly or optional ASan/UBSan job.
- Optional: raise the standard to C++17 (`std::string_view`, `std::optional`, structured
  bindings, `try_emplace`). C++11 is enough for everything below.

**Phase 1: Strings (low risk, high value).** `isoName`/`symbol` return `std::string`.
`searchPath` returns `std::string`. Names in input classes become `std::string`.
`filenameList` becomes `std::set<std::string>`.

**Phase 2: Owning arrays → `std::vector`.** Do `Matrix` first (self-contained, has its own
tests via the samples), then `PulseHistory`, `topSchedule`, `calcSchedule`, the output arrays,
`LibIdx`, and `VectorCache`/`TempLibType`. Remove the hand-written copy constructors,
assignment operators and destructors as each one becomes redundant.

**Phase 3: Lookup structures.** `Root` → `std::map<int,Root>`. `Result` →
`std::map<int,std::vector<double>>`. These carry the algorithmic gains (O(n·m) merge →
O(n log m)). Keep kza-sorted iteration so the output order does not change.

**Phase 4: Input-object lists.** Convert one class per PR, in dependency order:
`Norm`/`CoolingTime`/`Zone`/`Dimension` → `Flux`/`History`/`PulseLevel` →
`Schedule`/`ScheduleItem` → `Component`/`Mixture`/`Loading` → `Volume` (dual membership).
Each change removes the dummy-head idiom and the recursive destructor. `Input` becomes the
owner of `std::vector<std::unique_ptr<T>>`.

**Phase 5: `RateCache` → `std::list` + `std::unordered_map` LRU.** Benchmark before and after
on a large problem.

**Phase 6 (optional): `Chain`/`Node`/`TreeInfo` hot path.** Convert `Chain`'s arrays to
`std::vector`, which is safe. Leave the `Node` DFS stack until profiling shows a change
won't cost speed. Its structure is tied to `Chain::rates` pointer tables and the tree output
format.

### Effort estimate (rough)

| Phase | Size | Risk |
|---|---|---|
| 0 Safety net + bug fixes | S | Low |
| 1 Strings | M | Low |
| 2 Arrays | M | Low |
| 3 Root/Result | M | Medium (output ordering) |
| 4 Input lists | L (many small PRs) | Low–Medium |
| 5 RateCache | S | Low (benchmark) |
| 6 Chain/Node | L | Medium–High (performance) |

### Things to watch

- **Output ordering:** several lists are kept sorted by kza, and output and tree order depend on
  it. Use ordered containers (`std::map`, sorted `std::vector`), not `unordered_*`, wherever
  order is visible.
- **Pointer stability:** objects are cross-referenced by raw pointer (`Volume::mixPtr`,
  `Root::MixCompRef::mixPtr/compPtr`, `ScheduleItem::subSched`). Own them with
  `std::vector<std::unique_ptr<T>>`, or reserve up front, so that vector growth never moves an
  object something else points to.
- **Binary formats:** `ALARALib`/`ADJLib` write `int`/`float`/`long` with `fwrite`. Keep those
  layouts exactly. Vectors can feed `fwrite` through `.data()`.
- **The newer DataLib/FEIND code** already follows modern style. Use it as the in-repo
  reference for conventions.
