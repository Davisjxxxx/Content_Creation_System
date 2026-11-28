# Avatar V2 RC6 focused remediation handoff

**RC6_READY_FOR_INDEPENDENT_RECHECK**

## Immutable candidate

| Item | Value |
|---|---|
| Repository and branch | `Davisjxxxx/Content_Creation_System` · `rc6-focused-remediation` |
| Branch base | RC5 packaged source `7fcfa4a8c9ec93b1c2b92a9753354a258af3bce0` |
| RC6 build source | `e6f0995403c800ba20dbcf05737f664d3b457bb1` · tree `301b941309c4db31043d4e05824359276e34ac71` |
| Executable | `/home/jd/avatar_rc6/dist/AvatarV2.rc6/AvatarV2` |
| Executable SHA-256 | `ce3fe4e40d7e1ba4f2c4c44489d2ed5b4ad577c984fd9a38d09ba37717102de6` |
| Full bundle SHA-256 | `a5066b9bd6c7de0dfc68711e9bb920f417ac4bd77fb71acdfb78775321659119` · 42,710 entries |
| Source correspondence | 61 application code objects and seven bundled assets matched immutable Git blobs. The approved frontend HTML matches RC5 byte for byte. |
| Build environment | Linux x86-64, Python 3.14.4, PyInstaller 6.22.3, checked-in Linux spec with a fresh cache and separate work and output directories. |

The authoritative RC5 independent report and receipts are in `/home/jd/avatar-rc5-astra.g2N97c`. That review was archived on disk. The Git registry contains no matching RC5 independent audit commit or worktree. RC5 commit `71f9af89504617791d7ba6e926a0a5bd64286a09` is the implementation handoff. The RC1–RC4 audit refs, RC5 report, and preserved candidate trees remain in place. The three original RC5 probes included here match the archived copies byte for byte.

[Candidate checksum and correspondence](rc6_evidence/bundle-identity.json) · [Focused replays and receipts](rc6_evidence/observations.json)

## Five-finding correction matrix

| Finding | Reproduced on exact RC5 or its embedded code | RC6 change and rerun | Adjacent check and packaged evidence |
|---|---|---|---|
| F02 · Publication and deletion authority | The archived DesktopAPI voiceover path registered the inode of a substitute placed at the just-published path. The registry classified it as deletable. | `safe_output.publish_managed_output` creates the producing inode exclusively and retains the file and parent descriptors through admission. FFmpeg receives the inherited descriptor as its output. Publication links from the original descriptor with no replacement. Under its exclusive lock, `ownership.register_managed_asset` admits only the live acquisition and records the published identity. Delete verifies the record, retires the name into a private directory, then verifies the object that actually moved before unlinking. The RC6 replay refused ownership and deletion of the substituted inode. | Source exercises same-content, symlink and hard-link substitutes, replacement during registry persistence, persistence failure, and process exit before admission. The exact binary muxed an eight-frame sibling while preserving the occupied MP4 across two launches. Failed FFmpeg, decoder and registry controls kept the original and emitted no voiced result entry. Archive and correction collision controls preserved occupied destinations. |
| F06 · Durable admission | A real SQLite commit followed by a lost acknowledgement and blocked cleanup returned `AdmissionRejected`. The exact RC5 worker submitted the job on reopening. | `RenderQueue.add_many` re-reads the atomic batch decision after a commit error. A committed batch returns its original job IDs. Definitely absent rows allow rejection. An unreadable or inconsistent decision raises `AdmissionIndeterminate` with those IDs and preserves the checkpoints. The broker retains the charge for uncertainty. Restore consults SQLite before scheduling. | Injected rollback during a SQLite transaction and failed provisional cleanup. Across two packaged launches, the definitively rejected job produced zero prompts and the positive control produced one. The original post-commit fault returned the committed ID, then ran once. An unreadable decision returned the indeterminate ID and ran once after the next launch reconciled its durable row. |
| F06 · Prompt identity | Different strings for one fixture renderer let two jobs complete against the same ID and history result. | `ComfyUIProvider._submission_trace` derives the concrete address family, address and port from the actual connection before sending headers. Prompt claims bind that endpoint, prompt ID and one application attempt. History must echo that prompt ID and the attempt's unique client ID. Polling and scoped cancellation also verify the connected endpoint. | Exact worker admitted both jobs and sent both prompts. The repeated ID yielded one completion and one recovery result, with one renderer history poll and no replay after restart. A separate replay completed the first alias, admitted the other alias after exit, then rejected its reused ID on the second launch. The mismatched history echo entered recovery. Source exercised IPv4 and IPv6 aliases and concurrent provider calls. Existing global renderer authorization and cloud selection remained in their own gates. |
| F07 · Terminal state | A history commit succeeded while retiring the active checkpoint failed. The worker reported `error/failed` while durable history showed `done/complete`. | `RenderQueue._persist_history` commits a single terminal receipt. Once visible, that receipt governs the queue projection. Checkpoint retirement is retried on restart and a live retirement failure is diagnostic. A genuinely uncommitted terminal write records recovery where storage permits. The original physical permission fault left both views at `done/complete`. | Exact worker preserved the receipt byte for byte and retired the stale item on its second launch. A history-directory write failure yielded recovery with one prompt across launches. A forced process stop after acknowledgement did not replay. Source also checked post-replacement sync failure and unreadable existing history. |
| F05 and F11 · Final media and inspection evidence | A terminal response containing only a valid temporary image completed in the exact binary. A removed but still readable inspected image supplied the job-level verified label in archived History and Studio. | `ComfyUIProvider.render` requires completed success, a matched submission echo and explicit final artifact type. Queue finalization decodes and measures media. `inspection_contract.present_job` and `revalidate_item_inspections` restrict saved evidence to current outputs and their recorded digests, requirement and reference fingerprints, eligibility and mandatory assessments. | Exact worker completed the valid PNG and refused the temporary, one-byte, truncated, wrong-format and empty fixtures. Archive History and Studio and the bundled viewer logic displayed “Not inspected” for the removed candidate and its uninspected alternate. A positive complete-evidence control kept the verified label. Legacy local render claims lacking finality evidence appear uninspected. |

## Caller review

| Boundary | Callers and authority checked |
|---|---|
| Media acquisition and registration | Desktop voiceover and scene mux, Queue archive and candidate extraction, corrective archive, and reference staging use owned publication callbacks. Registry ownership cannot be granted from a pathname. Manual image import, Runway downloads, HTTP/local input staging, and scratch exports retain no-replace publication without conferring deletion authority. Studio deletion and staging eviction use the central guarded delete. |
| Admission and recovery | Desktop direct render and Designer, Studio and Forge batch/continuation, Presenter lesson/Runway batch, SDK broker and CLI reach `RenderQueue.add/add_many`. The offline producer takes the same writer lock. Bridge callers can receive the indeterminate result and stable IDs. An uncertain job retains its staged pins and budget charge. |
| Acknowledgement and finality | Base and corrective local submissions use the same provider transport identity and durable per-attempt prompt claims. `ComfyUIProvider.wait/render` check terminal completion and matched history, then carry only explicit renderer `output` entries into the media path. Partial failure outputs remain diagnostic. Runway retains its explicit provider and task receipts. |
| Terminal and inspection views | Restore, cancellation, scene-chain cancellation and worker finalization share the terminal-history commit helper. Queue, History and Studio use the same verification projection. The approved viewer consumes its per-output fields. |

## Prior findings and scope

| RC4 / original RC1 IDs | Reconciliation |
|---|---|
| F01 / 01 | Direct and standalone providers still deny absent authorization. Current DesktopAPI connected-peer checks are retained. The prior custom two-argument global authorizer limitation remains carried forward. |
| F02 / 02 | RC6 descriptor-bound acquisition closes the focused registry repro. RC5 ownership rows remain on disk. They lack creation evidence and are ineligible for destructive ownership in RC6. External import-sidecar consistency and renderer-side HTTP upload server concurrency remain inherited limitations. |
| F03 / 03, 06 | Existing staged ending, missing/legacy binding and unsupported reference route coverage retained. A measured Wan archive/scene run exercised two reference inputs. |
| F04 / 07 | Compound mandatory criteria regression retained. |
| F05 / 08, 09 | Current-output membership and finality are enforced. Changed-byte, changed-reference and missing-requirement controls remain negative. |
| F06 / 10, 11, 18 | Definitive admission, indeterminate recovery, prompt association and broker charging were retested. |
| F07 / 18 | Public state follows committed history and survives retirement failure. |
| F08 / 09, 10, 12 | Base and corrective checkpoints, scoped cancellation, candidate checkpoint failure, explicit mask and model-matched correction dispatch retained. The embedded corrective archive control passed. |
| F09 / 13 | Exact Wan worker kept requested 720×1280/80, submitted 480×832/81 and observed 160×96/8 distinct. |
| F10 / 14 | Original unknown-resource controls remain. The inherited resident-model unload and physical GPU release questions remain outside this focused correction. |
| F11 / 16 | Packaged temporary output and decode failures were retested. |
| F12 / 17 | Five host Bubblewrap controls passed. The inherited long AF_UNIX pathname limitation remains, with the short private temporary-base workaround. |
| F13 / 19 | Pin persistence and restart reconciliation controls retained. Indeterminate admissions keep their pins. The inherited live callback visibility limitation remains. |
| 04, 05, 15, 20, 21, 22, 23 | Existing scoped no-paid-fallback, optional QA controls, capability truth, swap/environment, source-only optional adapter, offline startup and exact-mask evidence carry forward. The frontend asset is unchanged. |

## Evidence boundaries

Implementation verification used separate app homes, restricted network namespaces, synthetic media and loopback services. The exact executable was selected by the launcher outside the source tree. Its built-in WebKit smoke reported four views, seven recipes and zero JavaScript errors. Deterministic registry and API fault injection used code extracted from the same executable. The packaged viewer logic was tested from the bundled asset. On the immutable build source, 511 tests passed and five inner-sandbox cases were skipped in the outer namespace. Those five passed separately on the host. The packaged receipt set contains 20 replay scenarios.

The Linux candidate uses procfs descriptors and directory-relative operations. Display testing used GTK Broadway software rendering with a private profile. No paid APIs, live GPU generation, Windows package, merge or deployment was exercised. Earlier candidate and owner-settings checksums matched preflight. The independent acceptance decision remains open.

## Replaying the evidence

Set `RC6_TEST_VENV` to the matching build interpreter environment. The wrapper creates isolated state, binds all source and bundle inputs read-only, and prints the directory containing the receipts.

```bash
export RC6_TEST_VENV=/home/jd/avatar_project/.venv314
bash docs/audit/rc6_evidence/replay.sh original binary_probe admission
bash docs/audit/rc6_evidence/replay.sh candidate binary_probe admission
bash docs/audit/rc6_evidence/replay.sh candidate binary_probe rejected
bash docs/audit/rc6_evidence/replay.sh candidate binary_probe aliases
bash docs/audit/rc6_evidence/replay.sh candidate binary_probe terminal
bash docs/audit/rc6_evidence/replay.sh candidate binary_probe media
bash docs/audit/rc6_evidence/replay.sh candidate corrective_probe
bash docs/audit/rc6_evidence/replay.sh candidate boundary_probe
bash docs/audit/rc6_evidence/replay.sh candidate ui_probe
```

The candidate renderer fixture echoes the submitted client ID for successful controls, matching ComfyUI's normal history shape. The rejected, uncertain, restart and temporary-artifact triggers remain explicit. The `wrong-echo` probe intentionally returns another attempt's client ID.
