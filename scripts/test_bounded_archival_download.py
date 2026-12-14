import copy
import unittest
from bounded_archival_download import DEFAULT_CAP,media_cap,validate_batch

def source(n=1,size=794452195):
    return dict(source_type="wikimedia_commons",license="https://creativecommons.org/licenses/by/3.0/",
                url="https://commons.wikimedia.org/wiki/File:fixture.webm",file_name="fixture.webm",author="Geometry Fixture",
                reviewed_large_original=dict(bytes=size,sha1=str(n)*40,page_id=n),
                source_window=dict(start_seconds=312,duration_seconds=23,basis="inspected discrete movement"))
class BoundedArchivalDownload(unittest.TestCase):
    def test_default_unchanged(self):
        self.assertEqual(media_cap({},None),DEFAULT_CAP)
    def test_pinned_pair_has_finite_allowance(self):
        a,b=source(),source(2,521605146)
        self.assertTrue(validate_batch([a,b]))
        self.assertEqual(media_cap(a,{"provider":"wikimedia_commons",**a["reviewed_large_original"]}),794452195)
    def test_fail_unknown_or_different_exact_origin(self):
        a=source();p=a["reviewed_large_original"]
        for x in (None,{"provider":"internet_archive",**p},{"provider":"wikimedia_commons",**p,"bytes":p["bytes"]-1},{"provider":"wikimedia_commons",**p,"sha1":"9"*40}):
            with self.assertRaisesRegex(ValueError,"does not match"):media_cap(a,x)
    def test_reject_unreviewed_or_unsafe_window(self):
        a=source()
        for window in (None,{"start_seconds":0,"duration_seconds":180,"basis":"bogus"},
                       {"start_seconds":float("nan"),"duration_seconds":16,"basis":"bogus"}):
            with self.assertRaises(ValueError):validate_batch([dict(a,source_window=window)])
        with self.assertRaises(ValueError):validate_batch([dict(a,license="https://creativecommons.org/licenses/by-sa/3.0/")])
    def test_total_budget_and_dedup(self):
        with self.assertRaises(ValueError):validate_batch([source(),source(2)])
        with self.assertRaises(ValueError):validate_batch([source(size=500000000),source(size=500000000)])
        with self.assertRaises(ValueError):validate_batch([source(),source(2),source(3)])
    def test_exclusion_does_not_spend_budget(self):
        self.assertTrue(validate_batch([dict(source(),skip_reason="invalid evidence"),source(2)]))
if __name__=="__main__":unittest.main()
