/*
 * Licensed to the Apache Software Foundation (ASF) under one or more
 * contributor license agreements.  See the NOTICE file distributed with
 * this work for additional information regarding copyright ownership.
 * The ASF licenses this file to You under the Apache License, Version 2.0
 * (the "License"); you may not use this file except in compliance with
 * the License.  You may obtain a copy of the License at
 *
 *     http://www.apache.org/licenses/LICENSE-2.0
 *
 * Unless required by applicable law or agreed to in writing, software
 * distributed under the License is distributed on an "AS IS" BASIS,
 * WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
 * See the License for the specific language governing permissions and
 * limitations under the License.
 */
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Paths;

import org.apache.seata.core.model.GlobalStatus;
import org.apache.seata.tm.TMClient;
import org.apache.seata.tm.api.GlobalTransaction;
import org.apache.seata.tm.api.GlobalTransactionContext;

/**
 * Official Seata TM client probe. It begins a branchless global transaction
 * and rolls it back; it does not open or modify a business database.
 */
public class SeataCheck {
    private static String quote(String value) {
        if (value == null) {
            return "null";
        }
        StringBuilder result = new StringBuilder("\"");
        for (int index = 0; index < value.length(); index++) {
            char character = value.charAt(index);
            switch (character) {
                case '\\':
                    result.append("\\\\");
                    break;
                case '"':
                    result.append("\\\"");
                    break;
                case '\n':
                    result.append("\\n");
                    break;
                case '\r':
                    result.append("\\r");
                    break;
                case '\t':
                    result.append("\\t");
                    break;
                default:
                    if (character < 0x20) {
                        result.append(String.format("\\u%04x", (int) character));
                    } else {
                        result.append(character);
                    }
            }
        }
        return result.append('"').toString();
    }

    public static void main(String[] args) throws Exception {
        if (args.length != 4) {
            throw new IllegalArgumentException("usage: SeataCheck <host> <port> <execution-id> <output>");
        }
        String host = args[0];
        String port = args[1];
        String executionId = args[2];
        String output = args[3];
        TMClient.init("ambari-mpack-seata-check", "default_tx_group");
        GlobalTransaction transaction = GlobalTransactionContext.getCurrentOrCreate();
        transaction.begin(60000, "ambari-mpack-seata-check");
        String xid = transaction.getXid();
        GlobalStatus beginStatus = transaction.getStatus();
        transaction.rollback();
        GlobalStatus rollbackStatus = transaction.getStatus();
        String result = "{\"schema_version\":1,\"execution_id\":" + quote(executionId)
                + ",\"host\":" + quote(host)
                + ",\"port\":" + quote(port)
                + ",\"xid\":" + quote(xid)
                + ",\"begin_status\":" + quote(beginStatus.name())
                + ",\"rollback_status\":" + quote(rollbackStatus.name()) + "}";
        Files.write(Paths.get(output), result.getBytes(StandardCharsets.UTF_8));
        System.exit(0);
    }
}
