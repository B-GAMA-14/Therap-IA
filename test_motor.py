import sys, cv2, time
sys.path.insert(0, 'ai_core')
from motor_fuzzy import MotorFuzzy

m = MotorFuzzy()
cap = cv2.VideoCapture(0)

print('Calibrando 3 segundos...')
for i in range(60):
    ret, frame = cap.read()
    if ret:
        res = m.procesar(frame)
        print('calib:', round(res.calib_pct,2), end='\r')
    time.sleep(0.05)

print()
print('Procesando...')
for i in range(10):
    ret, frame = cap.read()
    if ret:
        res = m.procesar(frame)
        api = res.to_api()
        print('cara:', api['cara'], '| emocion:', api['emocion'], '| fuzzy:', api['fuzzy'])
    time.sleep(0.3)

cap.release()
