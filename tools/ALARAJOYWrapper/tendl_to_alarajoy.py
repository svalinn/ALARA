# Import packages
import reaction_data as rxd
import tendl_processing as tp
import njoy_tools as njt
import xs_plotting as xp
import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
import argparse
import warnings
import logging
from pathlib import Path
from collections import defaultdict
from subprocess import TimeoutExpired
from openmc.data import endf

NOTIFY_NUC_COMPLETION = 'Finished processing {0}-{1}'

def make_argparser():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        '--decay_lib', '-d', required=True, nargs=2,
        help=('''
            Required argument pair to direct ALARAJOYWrapper to a decay data
                library. The first part of the argument is the path to either
                an EAF or UKDD pre-compiled decay file or a repository
                containing multiple decay files to be compiled internally. See
                the README.md for access to various decay library
                distributions.
        ''')
    )
    parser.add_argument(
        '--fendlFileDir', '-f', required=False, nargs=1,
        help=('''
            Optional argument to direct ALARAJOYWrapper to the directory
                containing the TENDL files to be processed. If left blank,
                --fendlFileDir will default to the current working directory.
        ''')
              
    )
    parser.add_argument(
        '--amalgamate', '-a', action='store_true',
        help=('''
            Optional argument to amalgamate all like-daughters of a given
                parent into a single row of the resultant DSV file file by
                adding the groupwise cross-section data for all reaction
                pathways that produce said daughter from each parent.
        ''')
    )
    parser.add_argument(
        # Temperature for NJOY run [Kelvin]
        '--temperature', '-t', required=False, nargs=1, default=[293.6]
    )
    parser.add_argument(
        '--redirect_warnings', '-r', action='store_true',
        help=('''
            Optional argument to redirect any non-fatal warnings that may
                arise to a log file.
        ''')
    )
    parser.add_argument(
        '--group_structure', '-g', required=False, nargs=1, default=['17'],
        help=('''
            Specification for group structure in which to convert TENDL cross-
                sections. See njoy_tools.set_group_structure() for specific
                details for acceptable forms in which to supply this argument.
        ''')
    )
    parser.add_argument(
        '--weight_function', '-w', required=False, nargs=1, default=[11],
        help=('''
            Specification for weight function with which to group TENDL cross-
                sections. See njoy_tools.set_weight_function() for specific
                details for acceptable forms in which to supply this argument.
        ''')
    )
    parser.add_argument(
        '--xs_plotting', '-x', action='store_true',
        help=('''
            Optional argument to comparatively plot all converted groupwise
                neutron cross-sections over the continuous energy cross-
                sections from the original TENDL file.
        ''')
    )
    parser.add_argument(
        '--prepro', '-p', action='store_true',
        help=('''
            Option to convert PREPRO-formatted CCFE-709 groupwise data into
            an ALARAJOY-formatted DSV. If true, must also provide the path to
            the directory containing PREPRO .asc GENDF files for the `-f`
            argument.
        ''')
    )
    parser.add_argument(
        '--gas_totals', '-X', action='store_false',
        help=('''
            Option to remove all gas total reactions (MTs 203-207). If not
            flagged, individual gas reaction pathways will be subtracted from
            these totals. If flagged, the (n,X[gas]) reactions will be removed
            entirely.
        ''')
    )
    return parser

def configure_logging(redirect_warnings=False):
    """
    Configure a logger to redirect output messages away from the terminal.

    Arguments:
        redirect_warnings (bool, optional): Option to redirect warning
            messages to a separate 'warnings.log' file to avoid cluttering
            the terminal with non-fatal warnings.

    Returns:
        None
    """

    logger = logging.getLogger()
    logger.setLevel(logging.INFO)

    formatter = logging.Formatter(
        '%(asctime)s - %(levelname)s: \n\t%(message)s',
        datefmt='%Y-%m-%d %H:%M:%S'
    )

    console_handler = logging.StreamHandler()
    console_handler.setFormatter(formatter)

    if redirect_warnings:
        console_handler.setLevel(logging.INFO)
        console_handler.addFilter(
            lambda record: record.levelno < logging.WARNING
        )

        warning_log = Path('warnings.log')
        warning_log.unlink(missing_ok=True)

        file_handler = logging.FileHandler(warning_log)
        file_handler.setLevel(logging.WARNING)
        file_handler.setFormatter(formatter)

        logger.addHandler(file_handler)
        warnings.simplefilter('always')
        logging.captureWarnings(True)

    logger.addHandler(console_handler)

def validate_tendl_source(
    endf_obj, tendl_dir, tendl_external_sources, element, A,
    tendl_version=None
):
    """
    For a given nuclide's TENDL file loaded as an openmc.data.endf.Evaluation,
        check that it is sourced from the provided TENDL version, to ensure
        that all files in its directory belong to the same distribution. For
        TENDL distributions 2015-25, up to 24 nuclide files may be sourced
        from ENDF/B-VII.1, JENDL-4.0, or ENDF/B-VIII.0. For these cases, a
        pre-loaded Pandas DataFrame containing reference information for each
        nuclide, TENDL case is checked to ensure compliance. If violations are
        found, a ValueError will be raised.

    Arguments:
        endf_obj (openmc.data.endf.Evaluation): OpenMC parsed-ENDF object.
        tendl_dir (pathlib._local.PosixPath): Path to the directory containing
            all of the individual TENDL files in the provided TENDL
            distribution.
        tendl_external_sources (pandas.DataFrame): DataFrame read in from the
            support file `tendl_external_sources.csv`, with data originally
            from https://tendl.imperial.ac.uk/.
        element (str): Chemical symbol of the target nuclide.
        A (str): Mass number for selected isotope.
        tendl_version (str or None, optional): Name of the TENDL distribution
            being iterated over. If this is the first file being checked
            within `tendl_dir`, then tendl_version must be None.
            (Defaults to None)
    
    Returns:
        tendl_version (str): Name of the TENDL  distribution being iterated
            over. Will be identical to the input tendl_version, unless this is
            the first file checked. If validation fails, then a ValueError is
            raised instead of any return.
    """

    endf_id = endf_obj.info['identifier'][0].split()[0].strip('--')
    if endf_id.startswith('TENDL'):
        if not tendl_version:
            tendl_version = endf_id

        elif tendl_version != endf_id:
            raise ValueError(
                'Nuclide files from multiple TENDL distributions present in' \
                f' {tendl_dir}: {endf_id}, {tendl_version}.' 
            )

    elif tendl_version and tendl_external_sources.at[
        f'{element}-{A}', tendl_version
    ] != endf_id:
        raise ValueError(
            f'Incorrect external source for {element}-{A} ({endf_id}) ' \
            f'given provided distribution {tendl_version}'
        )

    return tendl_version

def process_pendf(
    material_id, MTs, pKZA, mt_dict, temperature,
    endf_obj, tendl_dir, unresr_err_cases
):
    """
    Prepare and run initial NJOY run with MODER, RECONR, BROADR, UNRESR, and
        GASPR modules to prodece the requisite PENDF file for a subsequent
        NJOY run with GROUPR. Concurrently, update the set of MTs with total
        gas production values, store the KZA of the target nuclide, and create
        a dictionary of all isomeric pathways for each MT.

    Arguments:
        njoy_prep_input (string.Template): Unfilled Template object for the
            preparatory NJOY input file.
        material_id (int): Unique material identifier, defined by the ENDF-6
            Formats Manual
            (https://www.oecd-nea.org/dbdata/data/manual-endf/endf102.pdf).
        MTs (set): Set of all MTs from the original TENDL file.
        mt_dict (dict): Dictionary formatted data structure for mt_table.csv.
        temperature (float): Temperature at which to run NJOY modules.
        tendl_path (pathlib._local.PosixPath): Path to the original,
            unmodified TENDL file.
        tendl_dir (pathlib._local.PosixPath): Path to the directory in which
            the original TENDL nuclide files are contained.
        unresr_err_cases (list of str): List of all nuclides that required an
            increase in the fractional error tolerance for UNRESR.

    Returns:
        MTs (set): Updated set of all reaction types shared between the
            original TENDL file and the processed PENDF file, specifically
            including total gas production reactions.
        isomer_dict (collections.defaultdict): Dictionary keyed by reaction
            type (MT), with each MT containing a subdictionary of the MF from
            which the isomeric pathways are extracted. At the lowest MT/MF
            level has a list of all isomeric states of possible daughter
            nuclides for which there are cross-section data in the original
            TENDL file.
        njoy_error (str): Error message from the NJOY run. Empty string if run
            is successful.
        unresr_err_cases (list of str): Updated list of nuclides that required
            an increase in the fractional error tolerance for UNRESR, if the
            given nuclide was so.
    """

    element, A = tp.interpret_KZA(pKZA)
    njoy_error = ''

    # Run MODER, RECONR, BROADR, UNRESR
    # If fractional error tolerance to low for RECONR, can cause NJOY to time
    # out. If this occurs, increase error tolerance until NJOY can run
    # successfully.
    err = 0.001
    max_err = 0.02
    success = False
    while err <= max_err and not success:
        njoy_prep_input = njt.fill_input_template(
            njt.njoy_prep_input, material_id, MTs,
            element, A, mt_dict, temperature, err=err
        )
        njt.write_njoy_input_file(njoy_prep_input)
        pendf_path, prep_error, njoy_out = njt.run_njoy(
            element, A, material_id, 'PENDF', tendl_dir, timeout=300 # 5 mins
        )

        if not isinstance(prep_error, TimeoutExpired):
            success = True
            break

        err += 0.001

        print(
            f'NJOY timed out for {element}{A}. Increasing RECONR fractional '\
            f'reconstruction tolerance to {err:.3f}.'
        )

        if err > max_err:
            warnings.warn(
                f'NJOY repeatedly timed out for {element}{A} up to err='\
                f'{max_err:.3f}. Skipping file.'
            )
            return set(), dict(), prep_error

    # If UNRESR fails, run GASPR with PENDF output of BROADR with warning
    unresr_error_flag = '***error in rdunf2***'
    if prep_error and unresr_error_flag in njoy_out:
        warnings.warn(
            'UNRESR failed to produce cross-sections in the unresolved '\
            f'energy range for {element}-{A}:\n'\
            f'{njoy_out[njoy_out.find(unresr_error_flag):]}Skipping to GASPR.'
        )
        unresr_err_cases.append(f'{element}-{A}')
        gaspr_input = njt.fill_input_template(
            njt.gaspr_input, material_id, MTs, element, A,
            mt_dict, temperature, unresr_fail=True
        )
        njt.write_njoy_input_file(gaspr_input)
        pendf_path, gaspr_error, _ = njt.run_njoy(
            element, A, material_id, 'PENDF', tendl_dir
        )
        njoy_error += gaspr_error
    else:
        njoy_error += prep_error

    pendf_MTs = tp.compile_MTs_from_ENDF_obj(endf.Evaluation(pendf_path))
    MTs |= pendf_MTs.intersection(set(rxd.GAS_DF['total_mt']))
    isomer_dict = tp.determine_all_excitations(endf_obj, MTs)

    return MTs, isomer_dict, njoy_error, unresr_err_cases

def process_gendf(
    njoy_groupr_input, material_id, MTs, mt_dict, temperature, pKZA,
    isomer_dict, all_rxns, all_nucs, group_name, tendl_dir, gendf_parser,
    iwt=11, ign=17, ngn='', egn=''
):
    """
    Prepare and run NJOY run with GROUPR and iteratively extract cross-section
        data for each reaction type, with all excitation pathways to be saved
        in the all_rxns dictionary.

    Arguments:
        njoy_groupr_input (string.Template): Unfilled Template object for the
            GROUPR NJOY input file.
        material_id (int): Unique material identifier, defined by the ENDF-6
            Formats Manual
            (https://www.oecd-nea.org/dbdata/data/manual-endf/endf102.pdf).
        MTs (set): Set of all MTs from the original TENDL file.
        mt_dict (dict): Dictionary formatted data structure for mt_table.csv.
        temperature (float): Temperature at which to run NJOY modules.
        pKZA (int): KZA identifier of the target (parent) nuclide.
        isomer_dict (collections.defaultdict): Dictionary keyed by reaction
            type (MT), with each MT containing a subdictionary of the MF from
            which the isomeric pathways are extracted. At the lowest MT/MF
            level has a list of all isomeric states of possible daughter
            nuclides for which there are cross-section data in the original
            TENDL file.
        all_rxns (collections.defaultdict): Hierarchical dictionary keyed by
            parent nuclides to store all reaction data, with structured as:
            {parent:
                {daughter:
                    {MT:
                        {
                            'emitted': (str of emitted particles)
                            'xsections': (array of groupwise XS)
                        }
                    }
                }    
            }
        all_nucs (dict): Dictionary keyed by all nuclide KZAs in the decay
            library, with values of their half-lives (-1 for stable nuclides).
        group_name (str): Name of the group structure for groupwise
            conversion.
        tendl_dir (pathlib._local.PosixPath): Path to the directory in which
            the original TENDL nuclide files are contained.
        ign (str or int, optional): GROUPR neutron group structure parameter.
            ign = 1 for arbitrary group structures not contained in NJOY's
            built-in list of options. Default value corresponds to ign key for
            the Vitamin-J 175 energy group structure.
            (Defaults to 17)
        ngn (str, optional): Number of groups. Will be an empty string unless
            ign == 1.
            (Defaults to '')
        egn (str): Space-joined string of all energy group bounds in ascending
            order. Will be an empty string unless ign == 1.
            (Defaults to '')

    Returns:
        all_rxns (collections.defaultdict): Updated dictionary for all
            reaction pathways for the given parent and its MTs.
    """

    element, A = tp.interpret_KZA(pKZA)
    groupr_input = njt.fill_input_template(
        njoy_groupr_input, material_id, MTs, element,
        A, mt_dict, temperature, pKZA, isomer_dict,
        iwt=iwt, ign=ign, ngn=ngn, egn=egn
    )
    njt.write_njoy_input_file(groupr_input)
    gendf_path, njoy_error, _ = njt.run_njoy(
        element, A, material_id, 'GENDF', tendl_dir
    )

    if gendf_path:
        # Extract MT values again from GENDF file as there may be some
        # difference from the original MT values in the ENDF/PENDF files
        gendf_dict, nGroups, _ = gendf_parser.parse(gendf_path)
        gendf_MTs = gendf_dict[tp.RXN_XS_MF]['MTs']
        
        # Conditionally save group bounds from NJOY/GROUPR output
        if not Path(group_name.split()[-1]).is_file():
            njt.copy_energy_groups_from_njoy_output(
                group_name.split()[-1], nGroups
            )

        if MTs != gendf_MTs:
            diffs = sorted(MTs - gendf_MTs)
            warnings.warn(
                f'GENDF file missing MTs {diffs} present in the ' \
                f'original TENDL file for {element}-{A}.'
            )

        if gendf_MTs:
            all_rxns = tp.iterate_MTs(
                gendf_dict, mt_dict, pKZA, all_rxns, all_nucs, nGroups,
                isomer_dict=isomer_dict
            )
            print(NOTIFY_NUC_COMPLETION.format(element, A))

        else:
            warnings.warn(
                f'''The requested file (MF3) is not present in the
                ENDF file tree for {element}-{A}'''
            )
            with open('mf_fail.log', 'a') as fail:
                fail.write(f'{element}-{A} \n')

    else:
        warnings.warn(
            f'''Failed to convert {element}-{A}.
            NJOY error message: {njoy_error}'''
        )

    return all_rxns, nGroups

def collect_all_prepro_TENDL_data(
    prepro_tendl_dir, mt_dict, all_rxns, all_nucs, energy_bounds
):
    """
    As an alternate pathway to the standard NJOY-based processing procedure,
        if the path to a directory containing PREPRO-processed groupwise TENDL
        files is provided as the `-f` argument and the `-n` flag is included
        when running `main()`, then the reaction data from these files are
        parsed and stored directly to `all_rxns`. Nuclear data of this format
        is usable by FISPACT-II and is disbtributed through the NEA GitLab
        (https://git.oecd-nea.org/fispact/nuclear_data/), with options for
        both TENDL-2017 and TENDL-2014.

    Arguments:
        prepro_tendl_dir (pathlib._local.PosixPath): Path to the directory
            containing PREPRO-processed TENDL data files.
        mt_dict (dict): Dictionary formatted data structure for mt_table.csv.
        all_rxns (collections.defaultdict): Hierarchical dictionary keyed by
            parent nuclides to store all reaction data, with structured as:
            {parent:
                {daughter:
                    {MT:
                        {
                            'emitted': (str of emitted particles)
                            'xsections': (array of groupwise XS)
                        }
                    }
                }    
            }
        all_nucs (dict): Dictionary keyed by all nuclide KZAs in the decay
            library, with values of their half-lives (-1 for stable nuclides).
        energy_bounds (array-like): Ascending array of groupwise energy
            boundaries for the given group structure. 

    Returns:
        all_rxns (collections.defaultdict): Updated dictionary for all
            reactions and sub-pathways for all nuclides with TENDL files
            present in `prepro_tendl_dir`.
        nGroups (int): Number of energy groups into which the groupwise cross
            sections were calculated.
    """

    # File format from FISPACT NEA GitLab: {element}{A}g.asc
    # ("g" for "groupwise")
    for gendf_path in sorted(prepro_tendl_dir.glob(f'*g.asc')):
        gendf_dict, nGroups, pKZA = tp.GENDFParser(
            MFs=[tp.RXN_XS_MF, tp.RADIONUC_PRODUCTION_MF],
            prepro=True,
            energy_bounds=energy_bounds
        ).parse(gendf_path)

        all_rxns |= tp.iterate_MTs(
            gendf_dict, mt_dict, pKZA, all_rxns, all_nucs, nGroups,
            prepro=True
        )
        print(NOTIFY_NUC_COMPLETION.format(*tp.interpret_KZA(pKZA)))

    return all_rxns, nGroups

def subtract_gas_from_totals(all_rxns):
    """
    For any reaction that produces a gas daughter, subtract the individual
        cross-sections from the list of total gas production cross sections
        corresponding to MT = 203-207.

    Arguments:
        all_rxns (collections.defaultdict): Hierarchical dictionary keyed by
            parent nuclides to store all reaction data, with structured as:
            {parent:
                {daughter:
                    {MT:
                        {
                            'emitted': (str of emitted particles)
                            'xsections': (array of groupwise XS)
                        }
                    }
                }    
            }
    
    Returns:
        all_rxns (collections.defaultdict): Modified version of all_rxns with
            each reaction that produces a gas daughter calculating its cross-
            sections through subtraction from gas production totals.

    """

    gas_tuples = list(rxd.GAS_DF[['kza', 'total_mt']].itertuples(index=False))
    for parent in all_rxns:
        for gKZA, gMT in gas_tuples:
            gMT = str(gMT)
            if gKZA in all_rxns[parent] and gMT in all_rxns[parent][gKZA]:
                for gRxn in all_rxns[parent][gKZA]:
                    if gRxn != gMT:
                        all_rxns[parent][gKZA][gMT]['xsections'] -= (
                            all_rxns[parent][gKZA][gRxn]['xsections']
                        )

    return all_rxns

def remove_gas_total_rxns(all_rxns):
    """
    Remove all reactions whose MT corresponds the total production of light
        gas daughters (MTs 203-207). Alternative option to the default
        `subtract_gas_from_totals()`, instantiated by `args.gas_totals`.

    Arguments:
        all_rxns (collections.defaultdict): Hierarchical dictionary keyed by
            parent nuclides to store all reaction data, with structured as:
            {parent:
                {daughter:
                    {MT:
                        {
                            'emitted': (str of emitted particles)
                            'xsections': (array of groupwise XS)
                        }
                    }
                }    
            }
    
    Returns:
        all_rxns (collections.defaultdict): Modified version of `all_rxns`
            without any gas total reactions (MTs 203-207).
    """

    gas_total_mts = rxd.GAS_DF['total_mt'].to_numpy(dtype=str)
    for parent in all_rxns:
        for daughter in all_rxns[parent]:
            rxns = all_rxns[parent][daughter]
            for rxn in list(rxns):
                if rxn in gas_total_mts:
                    del rxns[rxn]

    return all_rxns

def combine_daughter_pathways(gas_filtered, nGroups):
    """
    Calculate cumulative cross-sections from all reaction pathways that
        produce like daughters.
    
    Arguments:
        gas_filtered (collections.defaultdict): Modified version of all_rxns
            that has already been processed by one of the two gas handling
            methods.
    
    Returns:
        amalgamated (collections.defaultdict): Reorganized version of
            gas_filtered, with combined reaction pathways from a single
            parent to like-daughters, with cumulative cross-sections. 
    """

    for parent in gas_filtered:
        for daughter, rxn_list in gas_filtered[parent].items():
            collapsed = {
                'emitted'    :  set(),
                'xsections'  :  np.zeros(nGroups)
            }

            for rxn in rxn_list.values():
                collapsed['emitted'].add(rxn['emitted'])
                collapsed['xsections'] += rxn['xsections']

            collapsed['emitted'] = ','.join(collapsed['emitted'])
            gas_filtered[parent][daughter] = { -1 : collapsed }

    return gas_filtered

def rxn_to_str(parent, daughter, MT, rxn):
    """
    Generate the list of strings to be written in a single row of the DSV file.

    Arguments:
        parent (int): KZA of the reaction's parent nuclide.
        daughter (int): KZA of the reaction's daughter nuclide.
        MT (int): Reaction identifying number.
        rxn (dict): Dictionary for the given reaction containing cross-section
            and emitted particle data.

    Returns:
        dsv_row (str): Joined string of all row data for a single reaction.
    """

    dsv_row = f'{parent} {daughter} {MT} {rxn['emitted']} '

    return dsv_row + ' '.join(str(xs) for xs in rxn['xsections'])

def store_results(
    dsv_path, all_rxns, nGroups, tendl_dir, tendl_version, group_name,
    weight_function, processing_code, decay_path, plotting, endf_obj_dict={}
):
    """
    Save groupwise-converted cross-section data to a space-delimited DSV file
        and optionally, individual reaction cross-section plots. The DSV file
        is written from the list of dictionaries, all_rxns, and produced by
        iterating through each reaction of each isotope to be processed. Each
        row in the resultant DSV file is ordered as such:
            pKZA dKZA emitted_particles non_zero_groups xs_1 xs_2 ... xs_n
        Each row can have different lengths, as only non-zero cross-sections
        are written out. The file is sorted by ascending parent KZA value.

        If the Boolean argument plotting is set to True, tools from the
        connected xs_plotting.py module are employed to save each individual
        reaction's groupwise cross-sections vs. energy comparatively with the
        original TENDL cross-sections, if applicable. These plots are saved
        according to the directory structure from 
        xs_plotting.set_plot_save_path(): TENDL-LIBRARY -> ELEMENT -> NUCLIDE.

    Arguments:
        dsv_path (pathlib._local.PosixPath): Filepath for the DSV file to be
            written.
        all_rxns (collections.defaultdict): Hierarchical dictionary keyed by
            parent nuclides to store all reaction data, with structured as:
            {parent:
                {daughter:
                    {MT:
                        {
                            'emitted': (str of emitted particles)
                            'xsections': (array of groupwise XS)
                        }
                    }
                }    
            }
        nGroups (int): Number of groups in the group structure according to
            which the cross-section data were processed.
        tendl_dir (pathlib._local.PosixPath): Path to the directory in which
            the original continuous-energy TENDL files from which the
            groupwise data was converted is located.
        tendl_version (str): Name of the TENDL distribution processed.
        group_name (str): Name of the group structure according to which
            GROUPR converted continuous energy cross-sections to groupwise
            cross-sections.
        weight_function (str): Name of the weight function with which GROUPR
            calibrated groupwise cross-section conversion calculations.
        processing_code (str): Name of the nuclear data processing code used.
            NJOY for standard ALARAJOY workflow, PREPRO if `-n` flag is
            applied for FISPACT-II formatted TENDL data.
        decay_path (pathlib._local.PosixPath): Path to the decay data library
            referenced for data processing.
        plotting (bool): Boolean to set whether to produce cross-section
            plots.
        endf_obj_dict (dict, optional): Dictionary with a key for each parent
            nuclide in the TENDL data source formatted as {element}{A}, with
            each having a single value of the `openmc.data.Evaluation()`
            object containing the nuclear data from the parsed ENDF-formatted
            file.
            (Defaults to {})

    Returns:
        None 
    """

    with open(dsv_path, 'w') as dsv:
        dsv.write(
            f'{nGroups} {tendl_version} {group_name} ' \
            f'{weight_function} {processing_code} {decay_path}\n'
        )
        for parent in sorted(all_rxns):
            element, A = tp.interpret_KZA(parent)
            for daughter in all_rxns[parent]:
                if parent != daughter:
                    for MT, rxn in all_rxns[parent][daughter].items():
                        if rxn['xsections'].sum() > 0:
                            # Save reaction data to DSV
                            dsv.write(
                                f'{rxn_to_str(parent, daughter, MT, rxn)}\n'
                            )

                            # Conditionally plot reaction groupwise/continuous
                            # data with xs_plotting.py tool
                            if plotting and endf_obj_dict:
                                fig, ax = plt.subplots(figsize=(10,6))

                                emitted = xp.ensure_emission_specificity(
                                    rxn['emitted'], daughter
                                )

                                continuous_dict = xp.extract_continuous_data(
                                    endf_obj_dict[f'{element}{A}'], MT
                                )

                                energies = njt.load_external_group_struct(
                                    group_name
                                )[-1]
                                groupwise_dict = {group_name : {
                                    'xs'          :    rxn['xsections'],
                                    'energies'    :    energies
                                }}

                                xp.plot_single_nuc_rxn_xs(
                                    ax, element, A, emitted,
                                    continuous_dict, groupwise_dict
                                )

                                plot_path = xp.set_plot_save_path(
                                    element, A, emitted, tendl_dir, group_name
                                )

                                plt.savefig(plot_path)

        if plotting:
            print(
                f'Cross-section plots saved to {plot_path.parents[2]}/, ' \
                'organized by element, nuclide, reaction.'
            )

        # End of File (EOF) signifier to be read by ALARAJOY
        dsv.write(str(-1))

def main():
    """
    Main method when run as a command line script.
    """

    argparser = make_argparser()
    args = argparser.parse_args()

    warnings.formatwarning = (
        lambda msg, cat, fname, lineno, file=None, line=None:
            f"{Path(fname).name}:{lineno}: {cat.__name__}: {msg}\n"
    )
    configure_logging(args.redirect_warnings)

    TAPE20 = Path('tape20')

    dir = njt.set_directory()
    search_dir = (
        Path(args.fendlFileDir[0]) if args.fendlFileDir else dir
    )
    temperature = args.temperature[0]
    ign, group_name, ngn, egn = njt.set_modifiable_groupr_parameters(
        args.group_structure, njt.NJOY_GROUPS
    )
    iwt, weight_function, _, _ = njt.set_modifiable_groupr_parameters(
        args.weight_function, njt.NJOY_WEIGHT_FUNCTIONS
    )

    mt_dict = rxd.process_mt_data(rxd.load_mt_table(dir / 'mt_table.csv'))
    endf6_MTs = set(mt_dict)

    decay_path, decay_lib_type = args.decay_lib
    ukdd_options = ['ukdd', 'ukaeadd', 'decay_2020', 'decay_2012']
    if decay_lib_type.lower() in ukdd_options:
        decay_lib_type = 'ukdd'

    if decay_lib_type.lower() not in ['ukdd', 'eaf']:
        raise ValueError(
            'Invalid library type. Must be either an EAF or UKDD release.'
        )

    decay_path = Path(decay_path)
    if decay_path.is_dir():
        rxd.resolve_decay_file_formatting_issues(decay_path, decay_lib_type)
        decay_path = rxd.compile_decay_lib(decay_path, decay_lib_type, dir)

    all_nucs = rxd.find_nucs_from_decay_lib(decay_path)
    all_rxns = defaultdict(lambda: defaultdict(dict))
    endf_obj_dict = {}

    if args.prepro:
        group_name = 'CCFE-709'
        _, energy_bounds = njt.load_external_group_struct(group_name)
        processing_code = 'PREPRO'
        all_rxns, nGroups = collect_all_prepro_TENDL_data(
            search_dir, mt_dict, all_rxns, all_nucs, energy_bounds
        )

    else:
        processing_code = 'NJOY'
        unresr_err_cases = []
        gendf_parser = tp.GENDFParser()
        tendl_version = None
        tendl_external_sources = pd.read_csv(
            'tendl_external_sources.csv', index_col='nuclide'
        )
        for file_properties in tp.search_for_files(search_dir):
            element, A, pKZA, endf_path = tuple(file_properties.values())
            TAPE20.write_bytes(endf_path.read_bytes())
            endf_obj = endf.Evaluation(TAPE20)
            tendl_version = validate_tendl_source(
                endf_obj, search_dir, tendl_external_sources, element, A,
                tendl_version=tendl_version
            )

            endf_obj_dict[f'{element}{A}'] = endf_obj
            MTs = tp.compile_MTs_from_ENDF_obj(endf_obj)

            if len((MTs - rxd.SPEC_MTS) - endf6_MTs) > 0:
                invalid_MTs = sorted((MTs - rxd.SPEC_MTS) - endf6_MTs)
                warnings.warn(
                    f'Invalid MTs in provided TENDL file for ' \
                    f'{element}{A}: {invalid_MTs}'
                )
            MTs = MTs.intersection(endf6_MTs)

            MTs, isomer_dict, njoy_prep_error, unresr_err_cases = (
                process_pendf(
                    endf_obj.material, MTs, pKZA, mt_dict, temperature,
                    endf_obj, search_dir, unresr_err_cases
                )
            )

            if not njoy_prep_error:
                all_rxns, nGroups = process_gendf(
                    njt.groupr_input, endf_obj.material, MTs, mt_dict, 
                    temperature, pKZA, isomer_dict, all_rxns,
                    all_nucs, group_name, search_dir, gendf_parser,
                    iwt=iwt, ign=ign, ngn=ngn, egn=egn
                )

            else:
                warnings.warn(
                    f'''PENDF preparation failed for {element}-{A}.
                    NJOY error message: {njoy_prep_error}'''
                )

            njt.cleanup_njoy_files(element, A)

        if unresr_err_cases:
            warnings.warn(
                f'A total of {len(unresr_err_cases)} TENDL files required ' \
                'an increase in UNRESR fractional error tolerance for the ' \
                f'following nuclides: {unresr_err_cases}'
            )

    # Handle gas total production cross-sections, per user specifications
    if args.gas_totals:
        gas_filtered = subtract_gas_from_totals(all_rxns)
    else:
        gas_filtered = remove_gas_total_rxns(all_rxns)

    if args.amalgamate:
        gas_filtered = combine_daughter_pathways(gas_filtered, nGroups)

    dsv_path = dir / 'cumulative_gendf_data.dsv'
    store_results(
        dsv_path, gas_filtered, nGroups, search_dir, tendl_version,
        group_name, weight_function, processing_code, decay_path,
        args.xs_plotting, endf_obj_dict
    )
    print(
        f'Neutron activation cross-sections converted to {nGroups} groups ' \
        f'according to the {group_name} group structure.'
    )
    print(f'Compiled decay data: {decay_path}')
    print(f'Reaction cross-sections: {dsv_path}')

if __name__ == '__main__':
    main()