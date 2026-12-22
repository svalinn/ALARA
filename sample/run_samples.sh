#!/bin/bash

# Run every sample input and write its output to output/.
#
# The ALARA executable defaults to ../bld/src/alara; override it with the
# ALARA environment variable, e.g.  ALARA=/path/to/alara ./run_samples.sh
#
# Exits non-zero if any sample fails unexpectedly, or if a sample that is
# expected to fail does not fail with its expected error.

# Run from the directory holding this script: the samples use relative paths.
cd "$(dirname "$0")"

# ALARA executable
ALARA=${ALARA:-../bld/src/alara}

# Samples that test an input error: ALARA must exit non-zero and the output
# must contain the given message.
declare -A EXPECTED_ERROR=(
  [sample13]="Error #400: Multiple top schedules"
)

# Print version information
${ALARA} -V || exit 1

# Setup output directories
rm -rf   output dump_files
mkdir -p output dump_files

# Run samples
failures=0
for sample in $(ls sample* | sort -V); do
  echo ${sample}
  ${ALARA} -v 3 -t output/${sample}.tree ${sample} > output/${sample}.out 2>&1
  status=$?

  expected=${EXPECTED_ERROR[${sample}]}
  if [ -n "${expected}" ]; then
    if [ ${status} -eq 0 ] || ! grep -q "${expected}" output/${sample}.out; then
      echo "FAIL: ${sample} should fail with '${expected}' (exit status ${status})"
      failures=$((failures+1))
    fi
  elif [ ${status} -ne 0 ]; then
    echo "FAIL: ${sample} exited with status ${status}; last lines of output:"
    tail -n 20 output/${sample}.out
    failures=$((failures+1))
  fi
done

if [ ${failures} -ne 0 ]; then
  echo "${failures} sample(s) failed"
  exit 1
fi
echo "All samples ran as expected"
