import json,sys
name,seccomp=sys.argv[1],sys.argv[2]
sc={"allowPrivilegeEscalation":True,"privileged":False,"procMount":"Unmasked","seccompProfile":{"type":seccomp},"appArmorProfile":{"type":"Unconfined"}}
print(json.dumps({"apiVersion":"v1","kind":"Pod","metadata":{"name":name,"labels":{"inix-row":"525"}},"spec":{"hostUsers":False,"restartPolicy":"Never","containers":[{"name":"t","image":"<registry>/ci/org-runner@sha256:aa43d1e268220d95385108e46e00f7cc9ec7f88869c618d8980a5ebd785fad11","command":["sleep","3600"],"securityContext":sc,"resources":{"limits":{"cpu":"4","memory":"8Gi","ephemeral-storage":"20Gi"},"requests":{"cpu":"500m","memory":"1Gi"}}}]}}))
