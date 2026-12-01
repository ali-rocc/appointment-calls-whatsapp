import {test} from 'node:test';
import assert from 'node:assert/strict';
import {filterAppointments} from '../static/appointment-filters.mjs';

const rows=[
  {patient_name:'إختبار تجربة',doctor:'Doctor A',status:'غير مؤكد',file_number:'١٢٣',appointment_id:'',phone:'+966500000101',reasons:['missing_appointment_id'],call_id:null},
  {patient_name:'Patient',doctor:'Doctor B',status:'Unconfirmed',file_number:'456',appointment_id:'A2',phone:'',reasons:['missing_phone'],call_id:null},
  {patient_name:'Sample',doctor:'Doctor A',status:'Confirmed',file_number:'789',appointment_id:'A3',phone:'+966550000102',reasons:['not_unconfirmed'],call_id:null},
  {patient_name:'Fixture',doctor:'Doctor A',status:'غير مؤكد',file_number:'890',appointment_id:'A4',phone:'+966560000103',reasons:[],call_id:null},
];
test('unconfirmed is independent of eligibility and supports both languages',()=>{
  assert.equal(filterAppointments(rows,{status:'unconfirmed'}).length,3);
  assert.equal(filterAppointments(rows,{status:'confirmed'}).length,1);
});
test('combined status, doctor and phone filters',()=>{
  assert.deepEqual(filterAppointments(rows,{status:'unconfirmed',doctor:'Doctor A',phone:'present'}),[rows[0],rows[3]]);
  assert.deepEqual(filterAppointments(rows,{phone:'missing'}),[rows[1]]);
});
test('Arabic names, digits, appointment IDs and local phone searches',()=>{
  for(const search of ['اختبار','0500000101','٥٠٠٠٠٠١٠١'])assert.deepEqual(filterAppointments(rows,{search}),[rows[0]]);
  assert.ok(filterAppointments(rows,{search:'١٢٣'}).includes(rows[0]));
  assert.deepEqual(filterAppointments(rows,{search:'a2'}),[rows[1]]);
});
test('eligibility, empty results and resetting filters',()=>{
  assert.deepEqual(filterAppointments(rows,{eligibility:'eligible'}),[rows[3]]);
  assert.equal(filterAppointments(rows,{status:'unconfirmed',eligibility:'excluded'}).length,2);
  assert.equal(filterAppointments(rows,{doctor:'Doctor B',phone:'present'}).length,0);
  assert.deepEqual(filterAppointments(rows,{}),rows);
});
test('filtering never changes call eligibility or source rows',()=>{
  const before=JSON.stringify(rows);
  const filters={status:'unconfirmed',doctor:'Doctor A'};
  assert.deepEqual(filterAppointments(rows,filters),filterAppointments(structuredClone(rows),filters));
  assert.equal(JSON.stringify(rows),before);
  assert.deepEqual(filters,{status:'unconfirmed',doctor:'Doctor A'});
});
