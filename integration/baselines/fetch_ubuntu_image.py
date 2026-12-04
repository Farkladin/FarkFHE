#!/usr/bin/env python3
"""Fetch Canonical's public arm64 Ubuntu OCI image through the host network.

Creates a Docker-load archive, checking every OCI blob digest. Anonymous pull
tokens stay in memory and are never logged. No image code is executed here.
"""
import gzip
import hashlib
import io
import json
from pathlib import Path
import shutil
import tarfile
import urllib.request

OUT=Path('.tools/baselines/ubuntu-24.04');OUT.mkdir(parents=True,exist_ok=True)
BASE='https://public.ecr.aws/v2/ubuntu/ubuntu'
token=json.load(urllib.request.urlopen('https://public.ecr.aws/token/?service=public.ecr.aws&scope=repository:ubuntu/ubuntu:pull',timeout=30))['token']
headers={'Authorization':'Bearer '+token,'Accept':'application/vnd.oci.image.index.v1+json, application/vnd.docker.distribution.manifest.list.v2+json, application/vnd.oci.image.manifest.v1+json, application/vnd.docker.distribution.manifest.v2+json'}

def get(path):
    with urllib.request.urlopen(urllib.request.Request(BASE+path,headers=headers),timeout=60) as response:return response.read()

def digest(data):return 'sha256:'+hashlib.sha256(data).hexdigest()

index=get('/manifests/24.04');index_obj=json.loads(index)
descriptor=next(m for m in index_obj['manifests'] if m.get('platform',{}).get('architecture')=='arm64' and m.get('platform',{}).get('os')=='linux')
manifest=get('/manifests/'+descriptor['digest']);assert digest(manifest)==descriptor['digest']
document=json.loads(manifest);config=get('/blobs/'+document['config']['digest']);assert digest(config)==document['config']['digest']
config_name=document['config']['digest'].split(':')[1]+'.json';(OUT/config_name).write_bytes(config)
layers=[]
for layer in document['layers']:
    data=get('/blobs/'+layer['digest']);assert digest(data)==layer['digest']
    name=layer['digest'].split(':')[1];folder=OUT/name;folder.mkdir(exist_ok=True)
    with gzip.GzipFile(fileobj=io.BytesIO(data)) as compressed,(folder/'layer.tar').open('wb') as raw:shutil.copyfileobj(compressed,raw)
    layers.append(name+'/layer.tar');print('verified layer',name[:12],layer['size'],flush=True)
archive_manifest=[{'Config':config_name,'RepoTags':['farkfhe-ubuntu:24.04'],'Layers':layers}]
(OUT/'manifest.json').write_text(json.dumps(archive_manifest))
with tarfile.open(OUT/'image.tar','w') as archive:
    for name in [config_name,'manifest.json',*layers]:archive.add(OUT/name,arcname=name)
(OUT/'provenance.json').write_text(json.dumps({'registry':'public.ecr.aws/ubuntu/ubuntu:24.04','index_digest':digest(index),'image_digest':descriptor['digest'],'config_digest':document['config']['digest'],'layers':document['layers']},indent=2)+'\n')
print(OUT/'image.tar',flush=True)
