# Android setup through two clean emulator boots

All six GitHub-hosted Ubuntu jobs booted and verified both a clean phone and a Wear emulator. Starting with the SDK installed reduced median time to readiness from **199.0s to 137.8s**. The median paired reduction was **61.2s (30.8%)**. Across the three pairs the reductions ranged from 53.4s to 91.6s.

**Preinstalling the SDK during every job erased the gain.** To simulate a prepared runner, we first installed the SDK on the same machine. That took a median 69.5s. Including that work, time to readiness was 7.0s slower and the complete job was 9.0s slower by median paired difference. A real deployment would need to spread the installation cost across jobs or overlap it with independent work.

**Where the time went.** The median OpenClaw toolchain interval took 100.0s fresh and 24.3s preinstalled. Creating, booting and checking both devices took 103.0s and 113.4s. These are separate medians.

## Measurements

[Download the job timings](timings.csv). The links below open the original GitHub Actions jobs. Ready time starts immediately before OpenClaw setup and ends once both clean devices respond. The full job also includes checkout, any preinstallation and cleanup. The job clock excludes scheduling.

### Pair 1

- [Fresh](https://github.com/michal-e2e/openclaw-mobile-ci/actions/runs/50898391651/job/157112235076) reached readiness in **199.0s**. The toolchain took 84.7s, the phone 56.5s and Wear 57.6s. The complete job took 209s.
- [Preinstalled](https://github.com/michal-e2e/openclaw-mobile-ci/actions/runs/50898391651/job/157112234006) reached readiness in **137.8s**. The toolchain took 24.3s, the phone 55.4s and Wear 57.9s. The complete job took 214s.
- Preinstallation added 66.1s up front. Including that work, readiness took 203.8s.

### Pair 2

- [Fresh](https://github.com/michal-e2e/openclaw-mobile-ci/actions/runs/50899148559/job/157114828097) reached readiness in **219.5s**. The toolchain took 116.5s, the phone 49.3s and Wear 53.5s. The complete job took 230s.
- [Preinstalled](https://github.com/michal-e2e/openclaw-mobile-ci/actions/runs/50899148559/job/157114827658) reached readiness in **128.0s**. The toolchain took 20.7s, the phone 54.2s and Wear 52.9s. The complete job took 239s.
- Preinstallation added 98.5s up front. Including that work, readiness took 226.5s.

### Pair 3

- [Fresh](https://github.com/michal-e2e/openclaw-mobile-ci/actions/runs/50899148559/job/157114828255) reached readiness in **196.8s**. The toolchain took 100.0s, the phone 50.7s and Wear 46.0s. The complete job took 214s.
- [Preinstalled](https://github.com/michal-e2e/openclaw-mobile-ci/actions/runs/50899148559/job/157114828087) reached readiness in **143.5s**. The toolchain took 26.0s, the phone 56.1s and Wear 61.2s. The complete job took 223s.
- Preinstallation added 69.5s up front. Including that work, readiness took 212.9s.

## Method and limits

On December 21, 2026 UTC we ran [pair one](https://github.com/michal-e2e/openclaw-mobile-ci/actions/runs/50898391651) and then [pairs two and three](https://github.com/michal-e2e/openclaw-mobile-ci/actions/runs/50899148559) on separate ubuntu-24.04 virtual machines. The last two pairs ran concurrently. Within each pair, the runner image versions matched, as did the metadata digests for all seven SDK packages. Host CPU and load may differ. A newly installed SDK may benefit from warm file pages or still be writing to disk.

All six jobs used the [same OpenClaw action](https://github.com/openclaw/openclaw/blob/03f9b2c7129259b2a2c2312241ed2e7b2f778dde/.github/actions/setup-android-toolchain/action.yml) at 03f9b2c7 with caches disabled, as in the [release workflow](https://github.com/openclaw/openclaw/blob/03f9b2c7129259b2a2c2312241ed2e7b2f778dde/.github/workflows/android-release-e2e.yml#L140-L147). The prepared case ran its SDK command-line and package installation blocks first, using isolated environment files. The measured action still performs its normal Java, SDK and KVM checks.

The [measurement script](https://github.com/michal-e2e/openclaw-mobile-ci/blob/726dcb9fbfea46e14b6e442dab7dfb66d623b1c4/benchmark/android.py) follows the [release boot sequence](https://github.com/openclaw/openclaw/blob/03f9b2c7129259b2a2c2312241ed2e7b2f778dde/scripts/android-release-e2e.ts#L678-L791) with fresh API 36 phone and API 34 Wear virtual devices, snapshots disabled. It checks boot completion, device identity, VSOCK, API level, ABI and final responsiveness. It stops before app installation.

These measurements apply to setup with the full SDK already present. A real runner image or remote cache has its own startup or transfer cost, which we did not measure. This experiment does not time an app build, application tests or the full OpenClaw pipeline. No SDK or app binaries were uploaded.
