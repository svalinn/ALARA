import numpy as np


def prep_arrays_for_measures(parent_nuc,
                             child_nucs,
                             predicted_sample_response_array,
                             true_sample_response_array,
                             delete_parent_nuc=True):
    '''
    Takes input arrays of activation responses and removes entries containing
    the original parent nuclide. Also calculates a sum of the responses across
    each row, and normalizes the array by the vector of sums.

    :param parent_nuc (str): name of irradiated nuclide 
    :param child_nucs (iterable of str): names of all possible daughter nuclides resulting from
    the irradiation of any parent nuclide (must contain the parent nuclide)
    :param predicted_sample_response_array: 2D numpy array or nested list of predicted activation responses,
    where the rows correspond to the different samples or irradiation conditions, and the columns 
    are correspond to the different daughter nuclides
    :param true_sample_response_array: 2D numpy array or nested list of ground-truth activation responses,
    where the rows correspond to the different samples or irradiation conditions, and the columns 
    correspond to the different daughter nuclides
    :param delete_parent_nuc (bool): Specify whether column with parent nuclide data should be deleted
    '''
    parent_idx = list(child_nucs).index(parent_nuc)
    sample_response_arrays = {
        'predicted': np.asarray(predicted_sample_response_array),
        'true': np.asarray(true_sample_response_array)
    }
    response_sum = {}
    rel_sample_responses = {}
    for case in sample_response_arrays.keys():
        if delete_parent_nuc is True:
            sample_response_array = np.delete(
                sample_response_arrays[case], parent_idx, axis=1)
        else:
            sample_response_array = sample_response_arrays[case]
        response_sum[case] = np.sum(sample_response_array, axis=1)
        rel_sample_responses[case] = np.divide(
            sample_response_array,
            response_sum[case].reshape(-1, 1),
            out=np.full_like(sample_response_array, np.nan),
            where=response_sum[case].reshape(-1, 1) != 0)

    return response_sum, rel_sample_responses


def make_child_ratio_vectors(predicted_sample_responses,
                             true_sample_responses):
    '''
    Calculates, for each sample and each child nuclide, the ratio between the predicted
    response value and the reference response value. The ideal value of this metric is 1.
    :param predicted_sample_responses: numpy array of shape (len(samples) x len(child nuclides))
    for prediction dataset
    :param true_sample_responses: numpy array of shape (len(samples) x len(child_nuclides)) for
    reference dataset
    '''
    child_ratio_vectors = np.divide(predicted_sample_responses,
                                    true_sample_responses,
                                    out=np.full_like(
                                        predicted_sample_responses, np.nan),
                                    where=true_sample_responses != 0)
    return child_ratio_vectors


def make_child_sum_ratio(predicted_response_sum, true_response_sum):
    '''
    Calculates for each sample the ratio between the sum of all predicted child nuclides
    and the sum of all reference child nuclides. The ideal value of this metric is 1.
    :param predicted_response_sum: numpy array of shape (len(samples),) containing the sums
    over all predicted child nuclides
    :param true_response_sum: numpy array of shape (len(samples),) containing the sums
    over all reference child nuclides  
    '''
    child_sum_ratio = np.divide(predicted_response_sum,
                                true_response_sum,
                                out=np.full_like(predicted_response_sum,
                                                 np.nan),
                                where=true_response_sum != 0)
    return child_sum_ratio


def make_norm_abs_diff(abs_diff_vectors):
    '''
    Calculates the magnitude (over the child nuclides) of the difference between the predicted and true datasets.
    The ideal value of this metric is 0.
    :param abs_diff_vectors: numpy array of shape (len(samples) x len(child_nuclides)) containing
    the differences between the predicted and reference responses
    '''
    norm_abs_diff = np.linalg.norm(abs_diff_vectors, axis=1)
    return norm_abs_diff


def make_cosine_similarity(predicted_sample_responses, true_sample_responses):
    '''
    Calculates (a ⋅ b) / (||a|| * ||b||), where a and b are the prediction and
    reference datasets. The ideal value of this metric is 1.
    :param predicted_sample_responses: numpy array of shape (len(samples) x len(child nuclides))
    for prediction dataset
    :param true_sample_responses: numpy array of shape (len(samples) x len(child_nuclides)) for
    reference dataset
    '''
    denominator = (np.linalg.norm(predicted_sample_responses, axis=1) *
                   np.linalg.norm(true_sample_responses, axis=1))

    cosine_similarity = np.divide(np.sum(predicted_sample_responses *
                                         true_sample_responses,
                                         axis=1),
                                  denominator,
                                  out=np.full_like(denominator, np.nan),
                                  where=denominator != 0)
    return cosine_similarity

def make_rel_diff_vectors(abs_diff_vectors, true_sample_responses):
    '''
    Calculates, for each sample and child nuclide, the ratio of the difference between the predicted
    and reference values, to the reference values. The ideal result of this metric is 0.
    :param abs_diff_vectors: numpy array of shape (len(samples) x len(child_nuclides)) containing
    the differences between the predicted and reference responses
    :param true_sample_responses: numpy array of shape (len(samples) x len(child_nuclides)) for
    reference dataset
    '''
    rel_diff_vectors = np.divide(abs_diff_vectors,
                                 true_sample_responses,
                                 out=np.full_like(abs_diff_vectors, np.nan),
                                 where=true_sample_responses != 0)
    return rel_diff_vectors


def make_norm_rel_diff(rel_diff_vectors):
    '''
    Calculates the magnitude (over the child nuclides) of the ratio of the difference between the
    predicted and reference datasets, to the reference dataset.
    '''
    norm_rel_diff = np.sqrt(np.nansum((rel_diff_vectors)**2, axis=1))
    return norm_rel_diff

def make_abs_diff_cos_errors(abs_diff_vectors, cosine_similarity):
    '''
    Calculates the ratio of the difference between the predicted and reference datasets,
    to the cosine similarity. Functions as a cosine correction. The ideal value of this
    metric is 0. 
    '''
    abs_diff_cos_errors = np.divide(abs_diff_vectors, 
                                        cosine_similarity.reshape(-1,1), 
                                        out=np.full_like(abs_diff_vectors, np.nan),
                                        where=cosine_similarity.reshape(-1,1) != 0)
    return abs_diff_cos_errors

def create_error_measures(response_sum, rel_sample_responses):
    '''
    Formulate different measures of error between predicted
    and ground-truth datasets.
    '''
    err_measures = {}

    abs_diff_vectors = rel_sample_responses['predicted'] - rel_sample_responses['true']

    err_measures['child_ratio_vectors'] = make_child_ratio_vectors(
        rel_sample_responses['predicted'], rel_sample_responses['true'])
    err_measures['child_sum_ratio'] = make_child_sum_ratio(
        response_sum['predicted'], response_sum['true'])
    err_measures['norm_abs_diff'] = make_norm_abs_diff(abs_diff_vectors)
    err_measures['abs_diff_vectors'] = abs_diff_vectors
    err_measures['cosine_similarity'] = make_cosine_similarity(
        rel_sample_responses['predicted'], rel_sample_responses['true'])
    err_measures['rel_diff_vectors'] = make_rel_diff_vectors(
        abs_diff_vectors, rel_sample_responses['true'])
    err_measures['norm_rel_diff'] = make_norm_rel_diff(
        err_measures['rel_diff_vectors'])
    err_measures['abs_diff_cos_errors'] = make_abs_diff_cos_errors(abs_diff_vectors, err_measures['cosine_similarity'])

    return err_measures
