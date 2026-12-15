import copy
import unittest
from candidate_frame_fence import validate_frame_fence

def fixed():
    return {"streams":[{"time_base":"1/12288","avg_frame_rate":"24/1","nb_frames":"3","start_pts":258}],
            "frames":[{"width":720,"height":1280,"pix_fmt":"yuv420p","interlaced_frame":0,
                       "best_effort_timestamp":258+n*512} for n in range(3)]}

class Tests(unittest.TestCase):
    def test_cfr_profile(self):
        self.assertEqual(validate_frame_fence(fixed(),[0,2])["frames"],3)

    def test_rejects_bad_frame_state(self):
        for field,v in (("height",1300),("pix_fmt","yuv444p"),("interlaced_frame",1),("best_effort_timestamp",258)):
            with self.subTest(field=field):
                f=fixed()
                f["frames"][1][field]=v
                with self.assertRaisesRegex(ValueError,"VIDEO_FRAME_FENCE"):validate_frame_fence(f,[0,2])

    def test_refuses_wrong_stream_metadata_and_indices(self):
        for field,v in (("nb_frames",9),("avg_frame_rate","25/1"),("start_pts",257)):
            f=fixed()
            f["streams"][0][field]=v
            with self.assertRaisesRegex(ValueError,"VIDEO_FRAME_FENCE"):validate_frame_fence(f,[0,2])
        for i in ([0,3],[2,1],[0,0],[-1],[]):
            with self.assertRaisesRegex(ValueError,"VIDEO_FRAME_FENCE_SAMPLE"):validate_frame_fence(fixed(),i)

if __name__=="__main__":unittest.main(verbosity=2)
