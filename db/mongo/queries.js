// Shramii AI Repair Visit Coordinator - MongoDB Indexes & Demo Queries
// Database: shramii_agent (run via: mongosh mongodb://localhost:27017/shramii_agent db/mongo/queries.js)

const targetDb = db.getSiblingDB("shramii_agent");

// 1. Recommended indexes matching docs/CONTRACT.md §7
targetDb.call_sessions.createIndex({ session_id: 1 }, { unique: true });
targetDb.call_sessions.createIndex({ run_id: 1, visit_id: 1 });
targetDb.call_sessions.createIndex({ requires_human: 1, urgency: 1, created_at: -1 });
targetDb.call_sessions.createIndex({ human_queue_tag: 1 });

targetDb.decision_logs.createIndex({ log_id: 1 }, { unique: true });
targetDb.decision_logs.createIndex({ session_id: 1, created_at: 1 });
targetDb.decision_logs.createIndex({ requires_human: 1, created_at: -1 });

// 2. Demo query: inspect one saved call session document
print("=== Sample saved call_sessions document ===");
printjson(targetDb.call_sessions.findOne({}, { _id: 0 }));

// 3. REQUIRED DEMO QUERY: find all call sessions escalated to a human
print("=== Cases sent to a human (call_sessions) ===");
printjson(
  targetDb.call_sessions
    .find(
      { requires_human: true },
      {
        _id: 0,
        session_id: 1,
        visit_id: 1,
        customer_id: 1,
        test_case_id: 1,
        urgency: 1,
        human_queue_tag: 1,
        "decision.reason": 1,
        created_at: 1,
      }
    )
    .sort({ created_at: -1 })
    .toArray()
);

// 4. Audit log query: find decision log entries marked for human review
print("=== Human handoff audit logs (decision_logs) ===");
printjson(
  targetDb.decision_logs
    .find(
      { requires_human: true },
      {
        _id: 0,
        log_id: 1,
        session_id: 1,
        agent_name: 1,
        event_type: 1,
        human_queue_tag: 1,
        urgency: 1,
        reason: 1,
        created_at: 1,
      }
    )
    .sort({ created_at: -1 })
    .toArray()
);
