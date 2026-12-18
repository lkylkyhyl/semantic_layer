"""P4–P6. Failure means NOT TRUE. Offsets preserve target occurrences including duplicate IDs."""
import numpy as np

from ..config import BITMAP_BYTES_MAX, DENSE_D_MAX, DENSE_BYTES_MAX, MAX_INDEX_BYTES


def dense_bytes(groups, d):
    return 8 * groups * (1 << d)


def dense_allowed(groups, d, extra=0):
    return d <= DENSE_D_MAX and dense_bytes(groups, d) + extra <= DENSE_BYTES_MAX


def failure_masks(truth):
    """truth is a sequence of Boolean columns, with SQL UNKNOWN represented by None."""
    masks = np.zeros(len(truth[0]), dtype=np.uint32)
    for j, col in enumerate(truth):
        if hasattr(col, "fill_null"):
            passed = col.fill_null(False).to_numpy(zero_copy_only=False)
        else:
            passed = np.asarray(col, dtype=bool)
        masks |= (~passed).astype(np.uint32) << j
    return masks


def zeta(hist):
    """In-place subset sum on rows of a power-of-two-width int64 matrix."""
    step = 1
    while step < hist.shape[-1]:
        v = hist.reshape(-1, 2*step)
        np.add(v[:, step:], v[:, :step], out=v[:, step:])
        step *= 2
    return hist


class MaskIndex:
    def __init__(self, groups, d, signature_ids, masks, *, postings=0):
        self.groups, self.d = groups, d
        self.ids = np.asarray(signature_ids, dtype=np.int64)
        self.masks = np.asarray(masks, dtype=np.uint32)
        self._bitmaps = self._sparse = self._dense = None
        self.extra = max(postings,self.ids.nbytes)+self.masks.nbytes+8*groups

    def bitmaps(self):
        if self._bitmaps is None:
            size = self.d * ((len(self.ids)+7)//8)
            if size > BITMAP_BYTES_MAX or size+self.extra > MAX_INDEX_BYTES:
                raise MemoryError("bitmap budget")
            self._bitmaps = tuple(np.packbits((self.masks & (1 << i)) == 0) for i in range(self.d))
        return self._bitmaps

    def sparse(self):
        if self._sparse is None:
            if self.ids.nbytes * 6 + self.extra > MAX_INDEX_BYTES:
                raise MemoryError("sparse working set")
            codes = (self.ids << self.d) | self.masks
            key, counts = np.unique(codes, return_counts=True)
            if key.nbytes*3 + self.extra + codes.nbytes > MAX_INDEX_BYTES:
                raise MemoryError("sparse histogram exceeds estimate")
            self._sparse = key >> self.d, key & ((1 << self.d)-1), counts
        return self._sparse

    def dense(self):
        if self._dense is None:
            if not dense_allowed(self.groups,self.d,self.extra):
                raise MemoryError("dense Zeta budget")
            hist = np.bincount((self.ids << self.d) | self.masks,
                               minlength=self.groups << self.d).reshape(self.groups, 1 << self.d)
            self._dense = zeta(hist)
        return self._dense

    def hits(self, subset, plan="P5"):
        if plan == "P4" and subset:
            bits = self.bitmaps()
            k = (subset & -subset).bit_length()-1
            result = bits[k].copy()
            subset &= subset-1
            while subset:
                result &= bits[(subset & -subset).bit_length()-1]
                subset &= subset-1
            return np.unpackbits(result, count=len(self.masks)).view(np.bool_)
        # This is also the exact ID restoration pass for counts-only plans.
        return (self.masks & subset) == 0

    def counts(self, subset, plan):
        if plan == "P6":
            return self.dense()[:, ((1 << self.d)-1)^subset]
        if plan == "P5":
            groups, masks, counts = self.sparse()
            keep = (masks & subset) == 0
            out = np.zeros(self.groups,dtype=np.int64)
            selected = groups[keep]
            if len(selected):
                starts = np.r_[0, np.flatnonzero(np.diff(selected))+1]
                out[selected[starts]] = np.add.reduceat(counts[keep],starts,dtype=np.int64)
            return out
        if plan == "P4":
            return np.bincount(self.ids[self.hits(subset,plan)], minlength=self.groups)
        raise ValueError(plan)
