"""复查院校申请证据。默认离线回放，联网仅保存候选，不直接更新已发布项目。"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import io
import json
import re
import sys
import time
import zlib
from xml.etree import ElementTree
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from threading import Lock
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from zipfile import BadZipFile, ZipFile


ROOT = Path(__file__).resolve().parents[2] / "raw" / "universities"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
HANDBOOK_HOSTS = {
    "handbook.monash.edu", "coursehandbook.mq.edu.au", "handbook.latrobe.edu.au",
    "handbook.flinders.edu.au",
}
# 信任边界由维护者控制，避免 PR 内的证据清单将定期任务指向非官方机器。
HOSTS = {
    *HANDBOOK_HOSTS,
    "api.studyprogrammes.ch", "alis.alberta.ca",
    "www.hu-berlin.de", "smfn.web.uniroma1.it", "apps.unimi.it", "www.service-public.gouv.fr",
    "www.univ-amu.fr", "www.ece.nus.edu.sg", "law1a.nus.edu.sg",
    "search.studyaustralia.gov.au", "www.su.ac.za", "masterschool.28digital.eu",
    "www.aalto.fi", "www.helsinki.fi", "www.oulu.fi", "www.uu.se",
    "www.kth.se", "www.chalmers.se", "liu.se", "www.universityadmissions.se", "www.su.se",
    "www.utwente.nl",
    "www.lut.fi", "www.utu.fi", "www.lunduniversity.lu.se", "www.umu.se",
    "www.dtu.dk", "www.ku.dk", "masters.au.dk", "www.en.aau.dk",
    "futurestudents.yorku.ca", "grad.usask.ca", "www.grad.ubc.ca", "uwaterloo.ca",
    "www.concordia.ca", "www.uvic.ca", "grad.uwo.ca", "graduate.carleton.ca", "gs.mcmaster.ca",
    "admission.kaist.ac.kr", "www.waseda.jp", "admissions.g30.nagoya-u.ac.jp",
    "www.uibk.ac.at", "www.uni-bayreuth.de", "www.uni-bonn.de", "www.epfl.ch", "ethz.ch",
    "study.uq.edu.au", "www.uow.edu.au", "www.uts.edu.au", "www.rmit.edu.au",
    "www.cdu.edu.au", "www.canterbury.ac.nz", "www.auckland.ac.nz", "www.flinders.edu.au",
    "www.curtin.edu.au", "www.westernsydney.edu.au", "www.uwa.edu.au", "bond.edu.au",
    "www.postgraduate.study.cam.ac.uk", "www.lse.ac.uk", "warwick.ac.uk", "sheffield.ac.uk",
    "www.bristol.ac.uk", "www.gla.ac.uk", "courses.leeds.ac.uk", "www.leeds.ac.uk",
    "www.southampton.ac.uk", "www.birmingham.ac.uk", "www.nottingham.ac.uk", "study.ed.ac.uk",
    "www.manchester.ac.uk", "www.alliancembs.manchester.ac.uk",
    "www.mcgill.ca", "www.torontomu.ca", "www.dal.ca", "www.sfu.ca", "www.uottawa.ca",
    "calendar.uoguelph.ca", "studieren.univie.ac.at", "internationalstudents.blog.liu.se",
    "www.polimi.it", "www.polito.it", "www.unipd.it", "economia.uniroma2.it", "www.unisr.it",
    "www.ub.edu", "www.uv.es", "www.upv.es", "www.upc.edu", "www.salleurl.edu", "www.us.es", "www.ie.edu",
    "www.universiteitleiden.nl", "www.tudelft.nl", "www.kuleuven.be", "onderwijsaanbod.kuleuven.be",
    "eng.kuleuven.be", "www.vub.be", "studiekiezer.ugent.be", "www.ugent.be", "www.uantwerpen.be",
    "degrees.asu.edu", "admission.asu.edu", "itsapps.gmu.edu", "www.gmu.edu", "catalog.gmu.edu",
    "grad.georgetown.edu", "sfs.georgetown.edu", "mccourt.georgetown.edu", "english.georgetown.edu",
    "econ.georgetown.edu", "analytics.georgetown.edu", "epidemiology.georgetown.edu", "government.georgetown.edu",
    "www.eduhk.hk", "aapsef.eduhk.hk", "aedi.eduhk.hk", "gs.eduhk.hk", "hpe.eduhk.hk", "ses.eduhk.hk",
    "www.aidcec.eduhk.hk", "fytgs.hkust.edu.hk", "prog-crs.hkust.edu.hk", "www.gs.cuhk.edu.hk",
    "comm.fss.um.edu.mo", "fah.um.edu.mo", "fba.um.edu.mo", "feg.um.edu.mo", "fic.um.edu.mo",
    "fsc.um.edu.mo", "grs.um.edu.mo", "mscfin.fba.um.edu.mo", "www.cb.cityu.edu.hk",
    "www.polyu.edu.hk", "ar.hkbu.edu.hk", "www.ln.edu.hk", "www.ntu.edu.sg",
    "newinti.edu.my", "www.ul.ie", "www.york.ac.uk", "www.exeter.ac.uk", "www.liverpool.ac.uk",
    "www.lboro.ac.uk", "www.surrey.ac.uk", "case.edu", "gradschool.duke.edu", "asegrad.tufts.edu",
    "www.keio.ac.jp", "www.eng.osaka-u.ac.jp", "www.tugraz.at", "www.strath.ac.uk", "online.lau.edu.lb",
    "www.swansea.ac.uk", "www.reading.ac.uk", "www.henley.ac.uk", "www.icmacentre.ac.uk",
    "www.stir.ac.uk", "www.st-andrews.ac.uk", "www.sc.edu", "graduate.unl.edu",
    "grad.admissions.uiowa.edu", "catalog.registrar.uiowa.edu", "slate.ua.edu", "graduate.ua.edu", "catalog.ua.edu",
    # 学校与研究生院通则，部分校方资料由学院单独发布。
    "adelaide.edu.au", "admissions.hse.ru", "admissions.ug.edu.gh", "cuni.cz", "drexel.edu",
    "duytan.edu.vn", "eng.kpfu.ru", "grad.msu.edu", "grad.ncsu.edu", "grad.uconn.edu",
    "gradadm.usc.edu", "gradapply.ku.edu", "gradschool.fsu.edu", "gradschool.psu.edu",
    "gradschool.uky.edu", "gradschool.umd.edu", "gradschool.utk.edu", "gradschool.vanderbilt.edu",
    "graduate.baylor.edu", "graduate.northeastern.edu", "graduate.rice.edu", "graduate.ucr.edu", "business.ucr.edu",
    "graduateschool.brown.edu", "graduateschool.nd.edu", "graduatestudies.uoregon.edu", "iitg.ac.in",
    "info.grad.wisc.edu", "law.uct.ac.za", "nust.edu.pk", "online.jcu.edu.au", "purdue.edu",
    "qau.edu.pk", "shooliniuniversity.com", "sites.cardiff.ac.uk", "uaeu.ac.ae", "w3.bilkent.edu.tr",
    "www.abdn.ac.uk", "www.admissions.uc.edu", "www.adu.ac.ae", "www.auth.gr", "www.bbk.ac.uk",
    "www.brookes.ac.uk", "www.brunel.ac.uk", "www.canberra.edu.au", "www.chula.ac.th",
    "www.colorado.edu", "www.cvut.cz", "www.global.hokudai.ac.jp", "www.gradstudies.pitt.edu",
    "www.hiroshima-u.ac.jp", "www.hull.ac.uk", "www.hw.ac.uk", "www.iastate.edu",
    "www.imt-atlantique.fr", "www.ip-paris.fr", "www.kent.ac.uk", "www.kyoto-u.ac.jp",
    "www.kyushu-u.ac.jp", "www.lancaster.ac.uk", "www.london.edu", "www.mines.edu",
    "www.murdoch.edu.au", "www.ou.edu", "www.royalholloway.ac.uk", "www.rwth-aachen.de",
    "www.sciencespo.fr", "www.stevens.edu", "www.stonybrook.edu", "www.studium.uni-mainz.de",
    "www.tgs.northwestern.edu", "www.tohoku.ac.jp", "www.tuwien.at", "www.u-bordeaux.fr",
    "www.uc3m.es", "www.uea.ac.uk", "www.ugr.es", "www.uni-augsburg.de", "www.uni-konstanz.de",
    "www.uni-mannheim.de", "www.uni-muenster.de", "www.uni-osnabrueck.de", "www.uni-stuttgart.de",
    "www.unicatt.it", "www.unisq.edu.au", "www.unistra.fr", "www.universite-paris-saclay.fr",
    "www.upm.es", "www.wlv.ac.uk", "www2.lehigh.edu", "iac.vt.edu", "www.tum.de", "www.uva.nl",
    # 专业目录与院系简章：只登记实际使用的官方主机，不放开整段域名。
    "www.uni-frankfurt.de", "backend.uni-heidelberg.de", "www.uni-heidelberg.de", "www.lmu.de",
    "www.inf.uni-hamburg.de", "www.tu-braunschweig.de", "www.tu-darmstadt.de",
    "www.uni-jena.de", "www2.uni-goettingen.de", "edu.fjfi.cvut.cz", "www.mff.cuni.cz", "welcome.uj.edu.pl",
    "formations.univ-grenoble-alpes.fr", "odf.u-paris.fr", "corsi.unibo.it", "www.uniroma1.it",
    "eseiaat.upc.edu", "www.uab.cat", "www.business-school.ed.ac.uk", "www.jbs.cam.ac.uk",
    "www.kcl.ac.uk", "www.dcu.ie", "www.uel.ac.uk", "www.wbs.ac.uk",
    "www.sydney.edu.au", "www.cityu.edu.hk", "mba.hkust.edu.hk", "www.cphs.chula.ac.th", "www.sasin.edu",
    "biz.korea.ac.kr", "isee.kyushu-u.ac.jp", "www.design.kyushu-u.ac.jp", "www.t.kyoto-u.ac.jp",
    "www.econ.tohoku.ac.jp", "www.imac.mech.tohoku.ac.jp", "www.material.tohoku.ac.jp",
    "iceec.civil.tohoku.ac.jp", "www.sci.tohoku.ac.jp",
    "academics.uky.edu", "math.as.uky.edu", "admissions.fiu.edu", "bulletins.psu.edu",
    "catalog.colostate.edu", "graduateschool.colostate.edu", "graduateprograms.brown.edu",
    "guide.wisc.edu", "www.mccormick.northwestern.edu", "biology.mcmaster.ca", "economics.mcmaster.ca",
    "math.mcmaster.ca", "mbarecruit.degroote.mcmaster.ca", "physics.mcmaster.ca", "pnb.mcmaster.ca",
    "osgoodepd.ca", "schulich.yorku.ca", "www.sauder.ubc.ca", "www.uoguelph.ca",
    "bogazici.edu.tr", "ce.bogazici.edu.tr", "cse.bogazici.edu.tr", "econ.bogazici.edu.tr",
    "ee.bogazici.edu.tr", "ie.bogazici.edu.tr", "me.bogazici.edu.tr", "pols.bogazici.edu.tr",
    "sco.bogazici.edu.tr", "sociology.bogazici.edu.tr", "swe.bogazici.edu.tr", "mfbe.bilkent.edu.tr",
    "files.su.ac.za", "mig-lib.uct.ac.za", "sit.uct.ac.za", "www.wits.ac.za", "www.aub.edu.lb", "www.bgu.ac.il",
    "admissions.isct.ac.jp", "educ.titech.ac.jp", "eprogram.eng.hokudai.ac.jp", "www2.sci.hokudai.ac.jp",
    "www.isct.ac.jp", "gsb.skku.edu", "course-search.apps.deakin.edu.au", "handbook.cqu.edu.au",
    "philosophy.site.ox.ac.uk", "www.history.ox.ac.uk", "www.hoa.ox.ac.uk", "www.law.ox.ac.uk",
    "www.stats.ox.ac.uk", "wiso.uni-koeln.de", "www.uni-wuerzburg.de",
    "bulletin.miami.edu", "catalog.colorado.edu", "catalog.iit.edu", "www.purdue.edu",
    "applymscenglish.unipi.it", "mse.ec.unipi.it", "www.unipi.it", "international.unicatt.it",
    "informatica.dieti.unina.it", "www.dipartimentodibiologia.unina.it", "cs-matematica-magistrale.unina.it",
    "computing.smu.edu.sg", "foodtech.sc.chula.ac.th", "www.cp.eng.chula.ac.th",
    "www.eng.chula.ac.th", "www.sis.sc.chula.ac.th", "catalog.mines.edu",
    "catalog.drexel.edu", "catalog.gatech.edu", "ou.edu", "ou-public.courseleaf.com",
    "chemical-biomolecular.engineering.uconn.edu", "chemistry.uconn.edu", "statistics.uconn.edu",
    "hankamer.baylor.edu", "history.artsandsciences.baylor.edu", "publichealth.robbins.baylor.edu", "www.ecs.baylor.edu",
    "csw.fsu.edu", "eng.famu.fsu.edu", "english.fsu.edu", "history.fsu.edu", "law.fsu.edu",
    "mathematics.fsu.edu", "music.fsu.edu", "nursing.fsu.edu", "philosophy.fsu.edu", "stat.fsu.edu",
    "wertheim.fsu.edu", "www.chem.fsu.edu", "www.cs.fsu.edu", "www.physics.fsu.edu",
    "cs.engr.uky.edu", "chemat.engr.uky.edu", "bme.engr.uky.edu", "ece.engr.uky.edu",
    "bio.as.uky.edu", "pa.as.uky.edu", "stat.as.uky.edu",
    "www.aau.dk", "kandidat.au.dk", "www.lu.se", "www.rca.ac.uk",
    "www.sociology.ox.ac.uk", "www.economics.ox.ac.uk", "irk.uj.edu.pl", "portal.fsv.cvut.cz",
    "humanities.uct.ac.za", "www.hse.ru", "af.hkbu.edu.hk", "www.psy.chula.ac.th",
    "sciences.sorbonne-universite.fr", "licences-masters-sante.univ-grenoble-alpes.fr",
    "formations.univ-amu.fr", "www.univ-lyon2.fr", "offre-de-formations.univ-lyon1.fr",
    "economia.web.uniroma1.it",
    "apply.global.brandeis.edu", "ed.psu.edu", "fst-informatique.univ-lyon1.fr", "musicanddance.uoregon.edu",
    "onlinepublichealth.gwu.edu", "wiwi.uni-mainz.de", "www.caa.ae", "www.master.economics.uni-mainz.de",
    "archive.handbook.unimelb.edu.au", "handbook.westernsydney.edu.au", "rp-handbooks.sydney.edu.au",
    "chemistry.artsandsciences.baylor.edu",
    "physics.artsandsciences.baylor.edu", "www.ajman.ac.ae",
    "bo.dsaj.gov.mo", "chem.vt.edu", "www.cspe.edu.hk", "www.um.edu.mo",
    "fciencias.ugr.es", "webs.ucm.es", "www.boe.es", "www.fst.vt.edu",
    "www.lawschool.cornell.edu",
    "applycentral.virginia.edu", "chbe.rice.edu", "economics.virginia.edu", "etudier.univ-grenoble-alpes.fr",
    "grd-archived-2025-2026.catalog.cuny.edu", "master.math.u-paris.fr", "mech.rice.edu", "msne.rice.edu",
    "news.cornell.edu", "phitem.univ-grenoble-alpes.fr", "physics.rice.edu", "tech.cornell.edu",
    "www.au.dk", "www.hkqr.gov.hk",
    "documents.manchester.ac.uk", "info.lse.ac.uk", "www.open.edu.au", "www.williamsroadlearning.vic.edu.au",
    "ce.kfupm.edu.sa", "ms.kfupm.edu.sa",
    "bulletin.kfupm.edu.sa", "cac.annauniv.edu", "ceg.annauniv.edu", "cfa.annauniv.edu",
    "kbs.kfupm.edu.sa", "oajd.ff.cuni.cz", "www.annauniv.edu",
    "www.kfupm.edu.sa",
    "gate.iitr.ac.in", "online.unimelb.edu.au", "study.auckland.ac.nz",
    "camd.northeastern.edu", "cph.osu.edu", "fisher.osu.edu", "history.georgetown.edu",
    "music.osu.edu", "online.osu.edu", "socwel.ku.edu",
    "cogsci.bogazici.edu.tr", "math.bogazici.edu.tr", "mbg.bogazici.edu.tr", "phys.bogazici.edu.tr",
    "psychology.bogazici.edu.tr", "sbe.bogazici.edu.tr", "che.bogazici.edu.tr", "mediastore.cc.bogazici.edu.tr",
    "archive.st-andrews.ac.uk", "jalii.law.nagoya-u.ac.jp", "www.cs.ox.ac.uk", "www.hum.nagoya-u.ac.jp",
    "www.smc.gov.sg", "admissions.nursing.vanderbilt.edu", "cms-cdn.lmu.de", "com.miami.edu",
    "download.uni-mainz.de", "isomer-user-content.by.gov.sg", "law.kyoto-u.ac.jp", "ordnungen.he.uni-mainz.de",
    "static.tn-mbamca.com", "www.boa.gov.sg", "www.cs.umd.edu", "www.ee.t.kyoto-u.ac.jp",
    "www.hokudai.ac.jp", "www.let.osaka-u.ac.jp", "www.snb.gov.sg",
    "eng.ox.ac.uk", "ibme.ox.ac.uk", "www.english.ox.ac.uk", "www.maths.ox.ac.uk",
    "www.doc.ic.ac.uk", "lucas.lboro.ac.uk", "assets.uni-augsburg.de", "etseib.upc.edu",
    "natur.cuni.cz", "calendar.adelaide.edu.au", "www2.acad.sc.chula.ac.th", "mediacom.korea.ac.kr",
    "apply.gwu.edu", "biology.georgetown.edu", "cee.duke.edu",
    "cap.ksu.edu.sa", "dent.ksu.edu.sa", "pharmacy.ksu.edu.sa",
    "alexu.edu.eg", "wafeden.alexu.edu.eg", "ugbs.ug.edu.gh",
    "caqc.alberta.ca", "venalacomplu.ucm.es",
    "chem.ku.edu", "csweb.rice.edu", "damore-mckim.northeastern.edu", "luddy.iu.edu",
    "www.esmlchula.com", "www.khoury.northeastern.edu",
    "www.seed.manchester.ac.uk", "www.udg.org.uk",
    "bulletin.brown.edu", "hhs.purdue.edu", "hums.manchester.ac.uk",
    "psychology.as.virginia.edu", "ss.bulletin.fsu.edu", "stat.cornell.edu", "support.psyc.vt.edu",
    "www.chem.pitt.edu", "www.econ.pitt.edu", "www.physicsandastronomy.pitt.edu",
    "ma.hse.ru", "policies.latrobe.edu.au", "postgraduate.foc.cu.edu.eg", "www.gtcs.org.uk",
    "www.kais.kyoto-u.ac.jp", "www.ls.tum.de", "www.pharm.tohoku.ac.jp", "www.qtac.edu.au",
    "www2.fish.hokudai.ac.jp",
    "gpa.fss.um.edu.mo", "images.bo.dsaj.gov.mo",
    "cu.edu.eg", "ed.lehigh.edu", "education.indiana.edu", "education.purdue.edu",
    "finearts.uky.edu", "mathematics.emory.edu", "online.iu.edu", "psychology.rice.edu",
    "publichealth.indiana.edu",
    "edugrad.korea.ac.kr", "gpmolbio2.uni-goettingen.de", "kulawschool.korea.ac.kr",
    "mba.ajou.ac.kr", "rules.ajou.ac.kr",
    "education.indianapolis.iu.edu", "education.umd.edu", "enrol.online.brunel.ac.uk", "gc.catalog.cuny.edu",
    "law.ua.edu", "mamme.masters.upc.edu", "onlinestudy.brunel.ac.uk", "peabody.vanderbilt.edu",
    "www.ccm.uc.edu", "www.cech.uc.edu", "www.education.pitt.edu",
    "assets.pharmacyregulation.org", "cbb.ethz.ch", "discoveruni.gov.uk", "kdvi.uva.nl",
    "www.eng.cam.ac.uk", "www.ifm.eng.cam.ac.uk", "www.public-health-edu.ch",
    "www.med.kyoto-u.ac.jp", "www.med.tohoku.ac.jp",
    "aacc.msu.edu", "biology.duke.edu", "chem.duke.edu", "online.msu.edu",
    "studyonline.uts.edu.au",
    "kursplaner.lu.se", "theo.kuleuven.be", "www.dent.kyushu-u.ac.jp", "www.gsefm.eu",
    "www.med.hokudai.ac.jp", "www.med.kyushu-u.ac.jp", "www.med.nagoya-u.ac.jp", "www.med.osaka-u.ac.jp",
    "www.phar.kyushu-u.ac.jp", "www.pharm.kyoto-u.ac.jp", "www.ps.nagoya-u.ac.jp",
    "jobs.aston.ac.uk", "www.lusem.lu.se", "www.psychologie.uni-heidelberg.de",
    "www.law.go.kr", "www.studyinkorea.go.kr",
    "bulletin.georgetown.edu", "chemistry.georgetown.edu",
    "seng.hkust.edu.hk", "www.skkumed.ac.kr",
    "philosophy.georgetown.edu", "psychology.georgetown.edu",
    "online.aston.ac.uk",
    "pedf.cuni.cz", "senat.univie.ac.at", "www.fa.cvut.cz",
    "ips.fsv.cuni.cz", "iss.fsv.cuni.cz", "kps.ff.cuni.cz", "mgmt.au.dk",
    "studuj.fsv.cuni.cz", "web.etf.cuni.cz",
    "cct.georgetown.edu", "hoan.korea.ac.kr", "law.chula-regist.com", "mathstat.georgetown.edu",
    "microbiology.georgetown.edu", "mse.korea.ac.kr", "science.korea.ac.kr", "www.reg.chula.ac.th",
    "www2.edu.chula.ac.th",
    "coloradosph.cuanschutz.edu", "engineering.ubc.ca", "publichealth.colostate.edu", "sociology.indiana.edu",
    "vancouver.calendar.ubc.ca",
    "fedlex.data.admin.ch", "www.corsi.unina.it", "www.edithcowancollege.edu.au", "www.hawthornenglish.edu.au",
    "www.swissuniversities.ch",
    "graduatestudies.uoguelph.ca", "mba.hanyang.ac.kr", "online.qut.edu.au", "studyonline.ecu.edu.au",
    "www.ap-graduate.tsukuba.ac.jp", "www.griffithcollege.edu.au",
    "backend.deqar.eu", "www.biologi.lu.se", "www.hist.lu.se",
    "on.abdn.ac.uk", "online.hull.ac.uk", "online.liverpool.ac.uk",
    "online.wlv.ac.uk", "online.york.ac.uk", "staffprofiles.bournemouth.ac.uk",
    "nursing.georgetown.edu", "www.ivybusiness.iastate.edu",
    "computing.yonsei.ac.kr", "me.yonsei.ac.kr", "physics.yonsei.ac.kr", "ysbfinance.yonsei.ac.kr",
    "studiegidswww.uhasselt.be",
    "civil.iitr.ac.in",
    "dsai.bogazici.edu.tr",
    "chem.korea.ac.kr", "ee.korea.ac.kr", "info.korea.ac.kr", "int.korea.ac.kr",
    "math.korea.ac.kr", "nursing.korea.ac.kr", "physics.korea.ac.kr", "psy.korea.ac.kr",
    "stat.korea.ac.kr",
    "abs.uva.nl", "batten.virginia.edu", "cas.lehigh.edu", "catalog.lehigh.edu",
    "gordon.northeastern.edu", "msbonline.georgetown.edu", "mse.vt.edu", "nursing.msu.edu",
    "sph.umd.edu", "www.biol.vt.edu", "www.iitg.ac.in", "www.phs.group.cam.ac.uk",
    "www.phys.vt.edu", "www.psychol.cam.ac.uk", "www.scuolapsb.unina.it",
    "www.arct.cam.ac.uk", "www.arts.kuleuven.be", "www.jura.uni-wuerzburg.de", "www.nvao.net",
    "zib.jura.uni-koeln.de",
    "antrag.akkreditierungsrat.de", "studyonline.acu.edu.au", "www.jura.lmu.de", "www.jura.uni-hamburg.de",
    "www.nateko.lu.se", "www.rewi.uni-jena.de", "www.studieren-in-niedersachsen.de",
    "fll.um.edu.mo",
    "fit.cvut.cz", "german.ff.cuni.cz", "ufar.ff.cuni.cz", "www.fbmi.cvut.cz",
    "www.ff.cuni.cz",
    "www.dent.tohoku.ac.jp", "www.wbs.ac.za",
    "business.rice.edu", "tippie.uiowa.edu",
    "fsci-wu.w.waseda.jp", "saap.ugr.es", "uni-koeln.de", "www.f08.uni-stuttgart.de",
    "www.jads.nl", "www.ncsc.gov.uk", "www.physik.uni-heidelberg.de", "www.sciencespo-aix.fr",
    "www.unibo.it",
    "allsh.univ-amu.fr", "arb.org.uk", "arch.kuleuven.be", "emba.bogazici.edu.tr",
    "iae-aix.univ-amu.fr", "master-info.univ-lyon1.fr", "neurocenter-unige.ch", "policy.acu.edu.au",
    "www.engc.org.uk", "www.hcpc-uk.org", "www.studiekeuze123.nl", "www.studyinnl.org",
    "www.urv.cat",
    "biomedicalprograms.georgetown.edu", "business.fiu.edu", "cec.fiu.edu", "cms.sc.edu",
    "dipfilosofia.web.uniroma1.it", "economics.osu.edu", "examregs.admin.ox.ac.uk", "law.fiu.edu",
    "math.osu.edu", "nursing.ouhsc.edu", "nursing.uky.edu", "nutrition.tufts.edu",
    "saras.web.uniroma1.it", "sem.cee.vt.edu", "www.business.pitt.edu", "www.gtc.ox.ac.uk",
    "www.idsai.manchester.ac.uk", "www.law.georgetown.edu", "www.lebow.drexel.edu", "www.publichealth.pitt.edu",
    "www.sant.ox.ac.uk", "www.sph.umn.edu",
    "aad.vt.edu", "acis.pamplin.vt.edu", "archenvironment.uoregon.edu", "artsci.utk.edu",
    "as.vanderbilt.edu", "bme.vt.edu", "cee.rpi.edu", "chem.utk.edu",
    "chemistry.cornell.edu", "chemistry.rpi.edu", "cinema.usc.edu", "compsci.rpi.edu",
    "computerscience.emory.edu", "computing.vanderbilt.edu", "design.vt.edu", "econ.vt.edu",
    "glid.georgetown.edu", "grad.business.uconn.edu", "gradadmissions.rpi.edu", "graduateadmissions.stonybrook.edu",
    "graduateschool.vt.edu", "laney.catalog.emory.edu", "math.rpi.edu", "math.vt.edu",
    "mba.vt.edu", "me.vt.edu", "nursing.catalog.emory.edu", "physics.rpi.edu",
    "physiology.georgetown.edu", "sph.emory.edu", "truettseminary.baylor.edu", "website.cs.vt.edu",
    "www.aoe.vt.edu", "www.cs.stonybrook.edu", "www.educ.cam.ac.uk", "www.education.tsukuba.ac.jp",
    "www.gsb.uct.ac.za", "www.law.gmu.edu", "www.mining.vt.edu", "www.stat.vt.edu",
    "www.uoregon.edu",
    "adaylar.bogazici.edu.tr", "admission.unisi.it", "ag.kyushu-u.ac.jp", "apply.unimi.it",
    "apply.unisi.it", "apply.unito.it", "biology2.web.ox.ac.uk", "catalog.bilkent.edu.tr",
    "chab.ethz.ch", "chem.ed.ac.uk", "chem.web.ox.ac.uk", "cmsguide.ewha.ac.kr",
    "dipantichita.web.uniroma1.it", "health.uct.ac.za", "is.hanyang.ac.kr", "lettres.sorbonne-universite.fr",
    "llc.ed.ac.uk", "me.korea.ac.kr", "uct.ac.za", "universitats.gencat.cat",
    "userlookup.uct.ac.za", "vu.nl", "www.agri.tohoku.ac.jp", "www.ajou.ac.kr",
    "www.drps.ed.ac.uk", "www.econ.hokudai.ac.jp", "www.econ.kyushu-u.ac.jp", "www.education.ox.ac.uk",
    "www.engg.nagoya-u.ac.jp", "www.kankyo.tohoku.ac.jp", "www.law.kyushu-u.ac.jp", "www.nzqa.govt.nz",
    "www.sed.tohoku.ac.jp", "www.sociology.cam.ac.uk", "www.sorbonne-universite.fr", "www.uct.ac.za",
    "www.univ-lyon1.fr", "www1.essex.ac.uk",
    "intranetsp.bournemouth.ac.uk", "cn.citystgeorges.ac.uk",
    "graduate.indianapolis.iu.edu",
    "catalog.iastate.edu",
    "apply.gs.dartmouth.edu", "healthsciences.dartmouth.edu", "comartsci.msu.edu", "www.duffield.cornell.edu",
    "cba.ksu.edu.sa", "cs.ksu.edu.sa", "graduatestudies.ksu.edu.sa", "medicine.ksu.edu.sa",
    "nursing.ksu.edu.sa", "www.uaeu.ac.ae", "fba.bilkent.edu.tr", "qme.bilkent.edu.tr",
    "iitr.ac.in", "ir.iitr.ac.in", "ma.iitr.ac.in", "application.uonbi.ac.ke",
    "en.lf1.cuni.cz", "study.fsv.cuni.cz", "www.prf.cuni.cz", "www.ug.edu.gh",
    "am.uni-koeln.de", "cs.uni-koeln.de", "hf-studium.uni-koeln.de", "math.uni-koeln.de",
    "phil-fak.uni-koeln.de", "philosophie.phil-fak.uni-koeln.de", "studieninteressierte.uni-koeln.de", "math.ethz.ch",
    "www.bwl.uni-hamburg.de", "www.chemie.uni-hamburg.de", "www.geschichte.uni-hamburg.de", "www.philosophie.uni-hamburg.de",
    "www.uni-goettingen.de", "www.uni-hamburg.de", "www.wiso.uni-hamburg.de", "masteres.ugr.es",
    "www.uam.es", "www.ucm.es", "www.tue.nl", "www.uhasselt.be",
    "www.ulb.be", "chemeng.hanyang.ac.kr", "graduate.cau.ac.kr", "physics.cau.ac.kr",
    "physics.hanyang.ac.kr", "www.ewha.ac.kr", "en.nagoya-u.ac.jp", "futuregrad.oia.hokudai.ac.jp",
    "www.eng.kyushu-u.ac.jp", "www.eng.tohoku.ac.jp", "www.ist.osaka-u.ac.jp", "www.kbs.keio.ac.jp",
    "www.law.tohoku.ac.jp", "www.osaka-u.ac.jp", "www.osipp.osaka-u.ac.jp", "www.sal.tohoku.ac.jp",
    "www.scc.kyushu-u.ac.jp", "www.sci.kyoto-u.ac.jp", "www.sci.kyushu-u.ac.jp", "www.sci.osaka-u.ac.jp",
    "aap.cornell.edu", "academicbulletins.sc.edu", "academiccatalog.umd.edu", "apps.grad.umn.edu",
    "bulletin.case.edu", "bulletin.iu.edu", "business.uoregon.edu", "business.vanderbilt.edu",
    "catalog.northeastern.edu", "catalogs.northwestern.edu", "cbe.rpi.edu", "che.vt.edu",
    "cph.uky.edu", "curriculum.law.georgetown.edu", "degrees.ku.edu",
    "ece.vt.edu", "ecse.rpi.edu", "engineering.dartmouth.edu", "engineering.msu.edu",
    "engineering.purdue.edu", "engineering.vanderbilt.edu", "english.artsandsciences.baylor.edu", "fairbanks.indianapolis.iu.edu",
    "ga.rice.edu", "gatton.uky.edu", "goizueta.emory.edu", "gpadmissions.osu.edu",
    "graduate.as.virginia.edu", "humanities.uoregon.edu", "kelley.iu.edu",
    "law.asu.edu", "law.uoregon.edu", "luddy.indianapolis.iu.edu", "mane.rpi.edu",
    "medschool.vanderbilt.edu", "mnm.uoregon.edu", "msb.georgetown.edu",
    "mse.rpi.edu", "naturalsciences.uoregon.edu", "nursing.duke.edu",
    "nursing.iu.edu", "nursing.vanderbilt.edu", "nursing.virginia.edu", "online.ua.edu",
    "scds.uoregon.edu", "science.indianapolis.iu.edu", "scs.georgetown.edu", "socialsciences.uoregon.edu",
    "socialwork.iu.edu", "spia.vt.edu", "statistics.artsandsciences.baylor.edu", "tuck.dartmouth.edu",
    "viterbigradadmission.usc.edu", "wpcarey.asu.edu", "www.artsci.uc.edu", "www.bc.edu",
    "www.business.uc.edu", "www.cahs.uc.edu", "www.ceas.uc.edu", "www.cs.cornell.edu",
    "www.daap.uc.edu", "www.darden.virginia.edu", "www.engineering.pitt.edu", "www.fuqua.duke.edu",
    "www.kellogg.northwestern.edu", "www.marshall.usc.edu", "www.mathematics.pitt.edu", "www.med.wisc.edu",
    "www.medill.northwestern.edu", "www.nursing.pitt.edu", "www.nursing.uc.edu", "www.sci.pitt.edu",
    "www.socialwork.pitt.edu",
}


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class PageText(HTMLParser):
    """只检查可见正文，不让脚本里的往年数据掩盖页面更新。"""

    def __init__(self, nuxt_data: bool = False, next_accordion: bool = False, handbook_year: str = "",
                 hrefs: set[str] | None = None, hull_course: bool = False, hw_url: str = "") -> None:
        super().__init__()
        self.hrefs = hrefs
        self.parts = []
        self.hidden = 0
        self.nuxt_data = nuxt_data
        self.handbook_year = handbook_year
        self.reading_data = False
        self.next_chunks = [] if next_accordion else None
        self.reading_next = False
        self.hull_course = hull_course
        self.reading_hull = False
        self.hull_entries = []
        self.hw_url = hw_url
        self.reading_hw = False

    def handle_starttag(self, tag, attrs):
        if tag == "a" and not self.hidden and self.hrefs is not None:
            href = dict(attrs).get("href")
            if href:
                self.hrefs.add(href)
        if self.next_chunks is not None and tag == "script" and not self.hidden:
            self.reading_next = True
        if self.hull_course and tag == "script" and not self.hidden:
            self.reading_hull = True
        if self.hw_url and tag == "script" and not self.hidden:
            self.reading_hw = True
        if (self.nuxt_data or self.handbook_year) and tag == "script" and not self.hidden:
            attributes = dict(attrs)
            data_id = "__NEXT_DATA__" if self.handbook_year else "__NUXT_DATA__"
            self.reading_data = (attributes.get("id") == data_id
                                 and attributes.get("type") == "application/json")
        if tag in {"script", "style", "noscript", "svg", "template"}:
            self.hidden += 1

    def handle_endtag(self, tag):
        if tag == "script":
            self.reading_data = False
            self.reading_next = False
            self.reading_hull = False
            self.reading_hw = False
        if tag in {"script", "style", "noscript", "svg", "template"} and self.hidden:
            self.hidden -= 1

    def add_fragment(self, value):
        if "<" not in value and "&" not in value:
            self.parts.append(value)
            return
        fragment = PageText()
        fragment.feed(value)
        fragment.close()
        self.parts.extend(fragment.parts)

    def handle_data(self, data):
        hw_prefix = "window.USE_IDP = false; window.__USE_HYDRATE__ = true; window.REDUX_DATA = "
        if self.reading_hw and data.startswith(hw_prefix):
            self.add_hw_requirements(data[len(hw_prefix):])
        prefix = "window.__reactRouterContext.streamController.enqueue("
        if self.reading_hull and data.startswith(prefix) and "entryRequirements" in data:
            chunk, end = json.JSONDecoder().raw_decode(data, len(prefix))
            if isinstance(chunk, str) and data[end:].strip() in (")", ");"):
                self.read_hull_entries(json.loads(chunk))
        if self.reading_next and data.startswith("self.__next_f.push(") and data.endswith(")"):
            chunk = json.loads(data[len("self.__next_f.push("):-1])
            if isinstance(chunk, list) and len(chunk) == 2 and chunk[0] == 1 and isinstance(chunk[1], str):
                self.next_chunks.append(chunk[1])
        # 阿姆斯特丹的申请问答由校方内嵌的 Nuxt JSON 渲染，不执行脚本。
        if self.reading_data:
            payload = json.loads(data)
            if self.handbook_year:
                self.add_handbook(payload)
                return
            if not isinstance(payload, list):
                raise ValueError("申请问答数据格式已改变")
            for value in payload:
                if isinstance(value, str) and value.strip():
                    self.add_fragment(value)
        elif not self.hidden:
            self.parts.append(data)

    def add_hw_requirements(self, data):
        """赫瑞瓦特线上项目：只取当前课程的入学面板，不执行脚本或读取相关推荐。"""
        # 保留引号内的文本，仅将校方序列化的裸 undefined 值还原为空。
        data = re.sub(r'"(?:[^"\\]|\\.)*"|(?<=[,:\[])undefined(?=[,}\]])',
                      lambda m: "null" if m[0] == "undefined" else m[0], data)
        try:
            course = json.loads(data)["routing"]["mappedEntry"]
            if course["hero"]["share"]["url"] != self.hw_url:
                raise ValueError("线上学位与归档地址不符")
            panel = course["entryRequirements"]["content"]
            english = panel["englishLanguageRequirements"]
            minimum = english["minimumReq"]
            fields = [item["value"] for item in panel["content"][0]["copy"]]
            fields.extend([english["intro"], minimum["ielt"], minimum["requirement"]])
        except (KeyError, TypeError, IndexError) as exc:
            raise ValueError("线上学位入学要求结构已改变") from exc
        for value in fields:
            if isinstance(value, str):
                self.add_fragment(value)

    def read_hull_entries(self, data):
        """赫尔大学用数组索引引用课程字段；拒绝多课程、负索引和无关联的分数。"""
        if not isinstance(data, list) or "entryRequirements" not in data:
            return

        def field(obj, name):
            if not isinstance(obj, dict) or name not in data:
                return None
            ref = obj.get(f"_{data.index(name)}")
            if type(ref) is int and 0 <= ref < len(data):
                return data[ref]
            return None

        key = f"_{data.index('entryRequirements')}"
        for obj in data:
            if isinstance(obj, dict) and key in obj:
                entry = field(obj, "entryRequirements")
                value = field(entry, "ieltsRequirements") if field(entry, "internationalApply") is True else None
                self.hull_entries.append(value)

    def add_handbook(self, payload):
        """只读取链接指定年份的课程正文，忽略年度切换菜单、编辑提示和推荐课程。"""
        try:
            course = payload["props"]["pageProps"]["pageContent"]
            year = str(course["implementation_year"])
        except (KeyError, TypeError) as exc:
            raise ValueError("课程手册缺少课程正文或实施年份") from exc
        if year != self.handbook_year:
            raise ValueError("课程手册实施年份与链接不一致")

        def add(value):
            if isinstance(value, str) and value.strip():
                self.add_fragment(value)
            elif isinstance(value, list):
                for item in value:
                    add(item)
            elif isinstance(value, dict):
                for key, item in value.items():
                    if key not in {"statement", "cl_id", "academic_item", "yearSwitcher"}:
                        add(item)

        for field in ("implementation_year", "code", "title", "course_code", "award_titles", "publish_suspension_closure",
                      "entry_requirements", "admission_requirements", "minimum_entry_requirements",
                      "english_language", "english_language_requirements", "entry_requirements_onshore",
                      "course_offering_notes"):
            add(course.get(field))
        # 仅核对实际开课点的状态，避免将已转入收尾教学的课程视为接收新生。
        locations = course.get("offering_loc_mode")
        if isinstance(locations, list) and len(locations) == 1 and isinstance(locations[0], dict):
            add(locations[0].get("status"))

    def add_accordions(self):
        """法兰克福站只取折叠面板正文；长段落由 Next 以字节长度标记、单独传输。"""
        stream = "".join(self.next_chunks)
        decoder = json.JSONDecoder()
        for match in re.finditer(r'"accordionItems":(?=\{)', stream):
            items, _ = decoder.raw_decode(stream, match.end())
            for item in items.values():
                if not isinstance(item, dict) or item.get("mgnl:template") != "spa-lm:components/accordionItemCopyButton":
                    continue
                value = item.get("text")
                if not isinstance(value, str):
                    continue
                if re.fullmatch(r"\$[0-9a-f]+", value):
                    marker = re.search(r"(?:^|\n)" + value[1:] + r":T([0-9a-f]+),", stream)
                    if not marker:
                        continue
                    size = int(marker[1], 16)
                    value = stream[marker.end():marker.end() + size].encode("utf-8")[:size].decode("utf-8")
                self.add_fragment(value)


def normalize(value: str) -> str:
    return " ".join(value.replace("\u200b", "").replace("\xad", "").split()).casefold()


def is_pdf(page: dict) -> bool:
    return page.get("content_type", "").split(";")[0].strip().lower() == "application/pdf"


def archive_suffix(page: dict) -> str:
    """监控与映射共用归档后缀；保留早期未标内容类型的网页快照。"""
    if is_pdf(page):
        return ".pdf.gz"
    if page.get("content_type", "").split(";")[0].strip().lower() == DOCX:
        return ".docx.gz"
    return ".html.gz"


def docx_text(url: str, content: bytes) -> str:
    """仅读取文档正文和表格段落，不解包到磁盘，不加载外部链接、批注或附件。"""
    try:
        with ZipFile(io.BytesIO(content)) as doc:
            part = doc.getinfo("word/document.xml")
            if part.file_size > 2_000_000:
                raise ValueError("DOCX 正文过大")
            xml = doc.read(part).decode("utf-8-sig")
        if "<!DOCTYPE" in xml:
            raise ValueError("DOCX 正文不应含文档类型声明")
        root = ElementTree.fromstring(xml)
    except (BadZipFile, KeyError, RuntimeError, ElementTree.ParseError) as exc:
        raise ValueError("DOCX 正文无法读取") from exc
    ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    paragraphs = ["".join(t.text or "" for t in p.findall(".//w:t", ns)).strip()
                  for p in root.findall("./w:body//w:p", ns)]
    if not any(paragraphs):
        raise ValueError("缺少 DOCX 正文段落")
    location = urlsplit(url)
    if location.netloc == "www.hkqr.gov.hk":
        # 香港资历名册所有记录共用一个导出端点，不能仅凭授位标题认定登记号。
        params = parse_qs(location.query)
        numbers = params.get("qr_reg_no", [])
        if (location.path != "/HKQR/enquirePublishedQr.do" or params.get("action_type") != ["exportDocx"]
                or len(numbers) != 1 or numbers[0] not in paragraphs):
            raise ValueError("资历名册登记号与请求不符")
    return normalize(" ".join(paragraphs))


def sitemap_links(content: bytes) -> set[str]:
    """只取校方站点地图中明确列为网页的 loc，排除子地图、注释和图片链接。"""
    try:
        text = content.decode("utf-8-sig")
        if "<!DOCTYPE" in text:
            raise ValueError("站点地图不应含有文档类型声明")
        root = ElementTree.fromstring(text)
    except ElementTree.ParseError as exc:
        raise ValueError("站点地图解析失败") from exc
    ns = "{http://www.sitemaps.org/schemas/sitemap/0.9}" if root.tag.startswith("{") else ""
    if root.tag != ns + "urlset":
        raise ValueError("不是网页站点地图")
    return {loc.text.strip() for loc in root.findall(f"{ns}url/{ns}loc") if loc.text}


def swiss_programme(url: str, content: bytes, hrefs: set[str] | None) -> str:
    """瑞士高校联合目录的单专业接口；只提取本条学位和入学字段，排除推荐链接。"""
    location = urlsplit(url)
    if location.netloc != "api.studyprogrammes.ch" or location.path != "/get_studyprogramme_details":
        raise ValueError("不是瑞士高校专业详情接口")
    try:
        data = json.loads(content)["data"]
        school = data["institute"]["name"]
        programme_id = str(data["id"])
    except (TypeError, KeyError) as exc:
        raise ValueError("目录缺少院校或专业身份") from exc
    if not school or not programme_id.isdecimal() or parse_qs(location.query).get("id") != [programme_id]:
        raise ValueError("瑞士目录返回的专业与请求不符")
    target = data.get("url")
    if hrefs is not None and isinstance(target, str) and target.startswith(("https://", "http://")):
        hrefs.add(target)
    parser = PageText()
    parser.add_fragment(school)
    for key in ("name", "degree_name", "description", "ects_description", "admission_requirements",
                "departement", "specialization", "admission_deadline", "tuition_fee", "semester_count", "semester_start"):
        value = data.get(key)
        if isinstance(value, str) and value:
            parser.add_fragment(value)
    return normalize(" ".join(parser.parts))


def visible_text(page: dict, content: bytes, *, hrefs: set[str] | None = None) -> str:
    """部分院校仅在招生简章中公布日期；按文档原顺序核对文字层。"""
    if archive_suffix(page) == ".docx.gz":
        return docx_text(page["url"], content)
    if page.get("studyprogrammes") is True:
        return swiss_programme(page["url"], content, hrefs)
    if page.get("sitemap") is True:
        urls = sitemap_links(content)
        if hrefs is not None:
            hrefs.update(urls)
        return normalize(" ".join(sorted(urls)))
    if is_pdf(page):
        from pypdf import PdfReader
        from pypdf.errors import PyPdfError
        try:
            reader = PdfReader(io.BytesIO(content))
            if hrefs is not None:
                # 仅接收 PDF 的外部链接批注。不执行脚本、文件动作，也不访问目标。
                for sheet in reader.pages:
                    for ref in sheet.annotations or ():
                        note = ref.get_object()
                        if not isinstance(note, dict) or note.get("/Subtype") != "/Link" or "/A" not in note:
                            continue
                        action = note["/A"]
                        if isinstance(action, dict) and action.get("/S") == "/URI" and isinstance(action.get("/URI"), str):
                            hrefs.add(action["/URI"])
            return normalize(" ".join(p.extract_text() or "" for p in reader.pages))
        except PyPdfError as exc:
            raise ValueError(f"招生简章解析失败：{exc}") from exc
    location = urlsplit(page.get("url", ""))
    host = location.netloc
    year = ""
    if page.get("next_handbook") is True and host in HANDBOOK_HOSTS:
        match = re.search(r"/(20[0-9]{2})/", location.path)
        if not match:
            raise ValueError("手册链接未指定学年")
        year = match[1]
    hw_online = (page.get("hw_online") is True and host == "www.hw.ac.uk"
                 and location.path.startswith("/online/study/postgraduate/"))
    parser = PageText(hrefs=hrefs, nuxt_data=page.get("nuxt_data") is True and host in {"www.uva.nl", "abs.uva.nl"},
                      hw_url=page["url"] if hw_online else "",
                      hull_course=page.get("hull_course") is True and host == "www.hull.ac.uk",
                      handbook_year=year,
                      next_accordion=page.get("next_accordion") is True and host == "www.uni-frankfurt.de")
    # 内罗毕旧申请系统在 UTF-8 文本中夹有单字节不换行空格。仅替换孤立字节，
    # 保留合法多字节字符；其余解码错误仍中止回放，不静默吞掉分数或日期。
    if host == "application.uonbi.ac.ke":
        text = content.decode("utf-8-sig", errors="surrogateescape").replace("\udca0", " ")
        text.encode("utf-8")
    else:
        text = content.decode("utf-8-sig")
    parser.feed(text)
    parser.close()
    if parser.next_chunks:
        parser.add_accordions()
    if len(parser.hull_entries) == 1 and isinstance(parser.hull_entries[0], str):
        parser.add_fragment(parser.hull_entries[0])
    return normalize(" ".join(parser.parts))


def missing_fields(page: dict, content: bytes) -> list[str]:
    """按学期限定搜索起点，避免同页旧学期的相同数字误报为未变化。"""
    # 课程目录即使名称不变也可能改指其他项目。只检查原文直链，不访问链接目标。
    hrefs = set() if "catalog_href" in page else None
    text = visible_text(page, content, hrefs=hrefs)
    missing = []
    if hrefs is not None:
        expected = page["catalog_href"]
        if isinstance(expected, str):
            expected = [expected]
        if not expected or not all(url in hrefs for url in expected):
            missing.append("project.url")
    if page.get("title") and normalize(page["title"]) not in text:
        missing.append("title")
    if page.get("anchor"):
        text = text.partition(normalize(page["anchor"]))[2]
    if not page["markers"]:
        raise ValueError("缺少申请字段检查点")
    return missing + [
        field for field, snippets in page["markers"].items()
        if not snippets or any(not s.strip() or normalize(s) not in text for s in snippets)
    ]


def digest(content: bytes) -> str:
    # 证据归档契约要求保存原响应的完整性摘要，不用动态 HTML 摘要判定招生政策变化。
    return "sha256:" + hashlib.sha256(content).hexdigest()


def check_url(url: str) -> None:
    parsed = urlsplit(url)
    if parsed.scheme != "https" or parsed.netloc not in HOSTS:
        raise ValueError("不是批次内的 HTTPS 官方地址")


class OfficialRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        check_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch(url: str, *, expected_type: str = "document") -> tuple[bytes, str]:
    check_url(url)
    request = Request(url, headers={"User-Agent": "RankingSelect/1.0 (admissions update check)"})
    with build_opener(OfficialRedirect()).open(request, timeout=20) as response:
        mime = response.headers.get_content_type()
        accepted = {
            "document": {"text/html", "application/pdf"},
            "docx": {DOCX},
            "sitemap": {"application/xml", "text/xml"},
            "studyprogrammes": {"application/json"},
        }[expected_type]
        if mime not in accepted:
            raise ValueError(f"响应类型不符：{mime}，应为 {sorted(accepted)}")
        limit = 15_000_000 if mime == "application/pdf" else 4_000_000
        data = response.read(limit + 1)
        if len(data) > limit:
            raise ValueError("响应超过归档大小限制")
        return data, response.geturl()


def check_page(folder: Path, page: dict, archive: Path | None = None) -> dict:
    """归档失败、访问受限和字段变化分别报告，均不授予人工核验状态。"""
    school, source = folder.parent.name, page["source_id"]
    row = {"school": school, "source_id": source, "url": page["url"]}
    if not re.fullmatch(r"[a-z0-9_-]+", source):
        raise ValueError("来源 ID 不合法")
    suffix = archive_suffix(page)
    name = source + suffix
    try:
        check_url(page["url"])
        if archive is None:
            content = gzip.decompress((folder / "27fall" / name).read_bytes())
            if digest(content) != page["content_hash"]:
                raise ValueError("原始证据与归档摘要不一致")
        else:
            kind = next((k for k in ("studyprogrammes", "sitemap") if page.get(k) is True), None)
            if suffix == ".docx.gz":
                kind = "docx"
            content, final_url = fetch(page["url"], expected_type=kind) if kind else fetch(page["url"])
            if is_pdf(page) != content.startswith(b"%PDF-"):
                raise ValueError("响应与归档的文件类型不同")
            row.update(final_url=final_url, retrieved_at=now(), content_hash=digest(content))
            dest = archive / school / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            with dest.open("xb") as out:
                out.write(gzip.compress(content, mtime=0))
            if final_url != page["url"]:
                row["redirected"] = True
        missing = missing_fields(page, content)
        row.update(missing=missing, status="changed" if missing or row.get("redirected") else "matched")
    except HTTPError as exc:
        row.update(status="blocked" if exc.code in {401, 403, 429} else "error", http_status=exc.code)
    except (OSError, ValueError, EOFError, zlib.error) as exc:
        row.update(status="error", error=str(exc))
    return row


def review_live(work, archive: Path) -> Counter:
    """同一主机串行限速，明确拒绝访问后停止；不同主机最多六组并行。"""
    groups = defaultdict(list)
    for folder, page in work:
        groups[urlsplit(page["url"]).netloc].append((folder, page))
    counts = Counter()
    lock = Lock()

    def review_host(items):
        blocked = None
        for i, (folder, page) in enumerate(items):
            if blocked:
                result = dict(school=folder.parent.name, source_id=page["source_id"],
                              url=page["url"], status="blocked", skipped_after=blocked)
            else:
                if i:
                    time.sleep(1.2)
                result = check_page(folder, page, archive)
                if result["status"] == "blocked":
                    blocked = page["source_id"]
            line = json.dumps(result, ensure_ascii=False)
            # 逐页落盘，任务中断也能保留已检查的范围。
            with lock:
                counts[result["status"]] += 1
                print(line, file=report, flush=True)
                if result["status"] != "matched":
                    print(line)

    with (archive / "report.jsonl").open("x", encoding="utf-8") as report:
        with ThreadPoolExecutor(max_workers=6) as pool:
            list(pool.map(review_host, sorted(groups.values(), key=len, reverse=True)))
    return counts


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--school", help="指定院校 ID，默认处理全部带检查点的院校")
    parser.add_argument("--source-id", help="只检查指定来源")
    parser.add_argument("--live", type=Path, metavar="新目录", help="联网复采，指定不存在的候选证据目录")
    args = parser.parse_args(argv)
    work = []
    manifests = [*ROOT.glob("*/raw/source_evidence.json"), *ROOT.glob("*/raw/27fall_evidence.json")]
    for manifest in sorted(manifests):
        if args.school and manifest.parents[1].name != args.school:
            continue
        data = json.loads(manifest.read_text(encoding="utf-8"))
        if data.get("cycle_id") != "27fall":
            continue
        for page in data["pages"]:
            if "markers" in page and (not args.source_id or page["source_id"] == args.source_id):
                work.append((manifest.parent, page))
    if not work:
        parser.error("未匹配到需要复查的来源")
    if args.live:
        if args.live.exists():
            parser.error("为保留历史，候选目录必须不存在")
        args.live.mkdir(parents=True)
    print(f"[{now()}] {'联网复采' if args.live else '离线核对'} {len(work)} 个来源", file=sys.stderr)
    if args.live:
        counts = review_live(work, args.live)
    else:
        counts = Counter()
        for folder, page in work:
            result = check_page(folder, page)
            counts[result["status"]] += 1
            if result["status"] != "matched":
                print(json.dumps(result, ensure_ascii=False))
    print(f"[{now()}] 复查结果：{dict(counts)}", file=sys.stderr)
    return int(counts["matched"] != len(work))


if __name__ == "__main__":
    raise SystemExit(main())
