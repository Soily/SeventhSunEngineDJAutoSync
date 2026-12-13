import unittest
from prepare import choose

class SelectionTests(unittest.TestCase):
    def setUp(self):
        self.cfg = {'target_playlist':'NAS Music','path_mappings':[{'source':r'C:\AudioAlias','target':r'\\example-server\share\Music'}]}
        self.item = {'action':'IMPORT_CANDIDATE','path':r'\\example-server\share\Music\Artist\song.mp3','size':123}
        self.report = {'dry_run':True,'playlist':'NAS Music','candidates':[self.item]}
    def test_select(self):
        self.assertEqual(choose(self.report,self.cfg)['music_file'],r'C:\AudioAlias\Artist\song.mp3')
    def test_wrong_playlist(self):
        self.report['playlist']='Other'
        with self.assertRaises(ValueError): choose(self.report,self.cfg)
    def test_empty(self):
        self.report['candidates']=[]
        with self.assertRaises(ValueError): choose(self.report,self.cfg)
    def test_wrong_root(self):
        self.item['path']=r'\\example-server\share\MusicBackup\song.mp3'
        with self.assertRaises(ValueError): choose(self.report,self.cfg)
    def test_skip_membership(self):
        self.report['candidates'].insert(0,{'action':'PLAYLIST_CANDIDATE'})
        self.assertEqual(choose(self.report,self.cfg)['size'],123)

if __name__=='__main__': unittest.main()

class VerificationTests(unittest.TestCase):
    def test_exact_membership(self):
        from types import SimpleNamespace as N
        from prepare import verified, key
        p = r'\\NAS\Music\song.mp3'
        item = {'path':p,'size':123}
        track = N(path=key(p),available=True,size=123,identity=('db',1))
        snap = N(tracks=[track],playlist_ids=[10],direct_members={('db',1)})
        mapper = N(comparison_key=key)
        self.assertTrue(verified(item,[(p,123,'ready')],[snap],mapper))
        snap.direct_members.clear()
        self.assertFalse(verified(item,[(p,123,'ready')],[snap],mapper))
    def test_requested_path_not_replaced(self):
        t=SelectionTests(); t.setUp()
        with self.assertRaises(ValueError):
            choose(t.report,t.cfg,r'\\example-server\share\Music\other.mp3')
    def test_duplicate_not_verified(self):
        from types import SimpleNamespace as N
        from prepare import verified, key
        p=r'\\NAS\Music\song.mp3'; t=N(path=key(p),available=True,size=1,identity=('db',1))
        s=N(tracks=[t,t],playlist_ids=[10],direct_members={t.identity})
        self.assertFalse(verified({'path':p,'size':1},[(p,1,'ready')],[s],N(comparison_key=key)))
