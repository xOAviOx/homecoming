from homecoming.grouping import group_patches, similarity


def test_similarity_is_weighted_by_changed_lines():
    jaccard, contained = similarity({"a": 8, "b": 2}, {"a": 8, "c": 2})
    assert jaccard == 8 / 12
    assert contained == 0.8


def test_identical_and_near_identical_patches_share_a_group():
    signatures = {
        1: {"a": 2, "b": 2},
        2: {"a": 2, "b": 2},
        3: {"a": 2, "b": 2, "c": 1},
        4: {"z": 5},
    }
    groups, links = group_patches(signatures)
    assert groups == [[1, 2, 3], [4]]
    assert links == []


def test_patch_contained_in_a_larger_one_is_linked_not_grouped():
    groups, links = group_patches({1: {"a": 2}, 2: {"a": 2, "b": 3, "c": 3}})
    assert groups == [[1], [2]]
    assert [(link.a, link.b, link.similarity) for link in links] == [(1, 2, 1.0)]


def test_partial_overlap_below_both_thresholds_stays_apart():
    groups, links = group_patches({1: {"a": 2, "b": 2}, 2: {"a": 2, "c": 2}})
    assert groups == [[1], [2]]
    assert links == []


def test_grouping_is_transitive():
    signatures = {
        1: {"a": 4, "b": 1},
        2: {"a": 4},
        3: {"a": 4, "c": 1},
    }
    groups, _ = group_patches(signatures)
    assert groups == [[1, 2, 3]]


def test_patch_without_fingerprints_is_its_own_group():
    groups, links = group_patches({1: {}, 2: {}, 3: {"a": 1}})
    assert groups == [[1], [2], [3]]
    assert links == []
